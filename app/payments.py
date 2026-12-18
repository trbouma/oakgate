"""Lightning address receiving directly into each user's custodial Acorn."""
import asyncio
import json
import logging
import re
import time
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.custody import Busy
from app.identity import ServiceIdentity
from app.payment_config import PaymentSettings
from app.payment_mint import CashuMint, MintCompatibilityError
from app.payment_store import PaymentStore, PaymentBusy
from app.zaps import encode_lnurl, validate_zap, public_relay

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_COMMENT_CHARS = 255
HEADERS = {'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-store'}


class PaymentService:
    def __init__(self, wallets, origin, config=None, mint=None, identity=None):
        self.wallets = wallets
        self.origin = origin.rstrip('/')
        self.config = config or PaymentSettings.from_env()
        self.identity = identity or ServiceIdentity(wallets.store)
        self.store = PaymentStore(wallets.store)
        self.mint = mint or CashuMint(self.config.require_description_hash)
        self.relays = [public_relay(r) for r in self.config.relays]

    def address(self, handle):
        parsed = urlsplit(self.origin)
        if not self.config.enabled or parsed.scheme != 'https' or parsed.port is not None:
            return None
        return f'{handle.lower()}@{parsed.hostname}' if handle else None

    def discovery(self, handle):
        handle = handle.lower()
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{2,31}', handle) or not self.address(handle):
            raise ValueError('Lightning address not found')
        owner = self.wallets.store.address_owner(handle)
        wallet = self.wallets.store.get(owner) if owner else None
        if not wallet or wallet['status'] != 'active':
            raise ValueError('Lightning address not found')
        self.wallets.relay(wallet['material']['relay'])
        pubkey = self.wallets.backend.public_identity(wallet['material'])['hex']
        address = self.address(handle)
        metadata = json.dumps([['text/plain', f'Payment to {address}'], ['text/identifier', address]], separators=(',', ':'))
        snapshot = {'owner': owner, 'handle': handle, 'metadata': metadata, 'pubkey': pubkey, 'service_pubkey': self.identity.pubkey}
        token = self.wallets.store.cipher.encrypt(json.dumps(snapshot).encode()).decode()
        return {'tag': 'payRequest', 'callback': f'{self.origin}/lnurl/callback/{token}',
                'minSendable': self.config.min_sat * 1000, 'maxSendable': self.config.max_sat * 1000,
                'metadata': metadata, 'commentAllowed': MAX_COMMENT_CHARS, 'allowsNostr': bool(self.identity.pubkey),
                **({'nostrPubkey': self.identity.pubkey} if self.identity.pubkey else {})}

    async def invoice(self, token, amount, nostr=None, comment=None):
        if comment is not None and len(comment) > MAX_COMMENT_CHARS:
            raise ValueError('Payment comment is too long')
        if not self.config.enabled:
            raise ValueError('Receiving payments is paused')
        if len(token) > 4096 or not re.fullmatch(r'[0-9]{1,12}', amount):
            raise ValueError('Invalid payment request')
        try:
            snapshot = json.loads(self.wallets.store.cipher.decrypt(token.encode(), ttl=900))
        except (InvalidToken, ValueError):
            raise ValueError('Payment link expired; resolve the Lightning address again') from None
        msat = int(amount)
        if msat % 1000 or not self.config.min_sat * 1000 <= msat <= self.config.max_sat * 1000:
            raise ValueError('Use a whole-satoshi amount within the advertised limits')
        wallet = self.wallets.store.get(snapshot['owner'])
        if not wallet or wallet['status'] != 'active':
            raise ValueError('Acorn unavailable')
        self.wallets.relay(wallet['material']['relay'])
        if self.wallets.backend.public_identity(wallet['material'])['hex'] != snapshot['pubkey']:
            raise ValueError('Acorn identity changed')
        zap, targets = None, self.relays.copy()
        if nostr is not None:
            if not self.identity.pubkey or snapshot.get('service_pubkey') != self.identity.pubkey:
                raise ValueError('Resolve the Lightning address again for the service identity')
            zap, requested = validate_zap(nostr, msat, snapshot['pubkey'],
                                          encode_lnurl(f"{self.origin}/.well-known/lnurlp/{snapshot['handle']}"), provider=self.identity.pubkey)
            targets = list(dict.fromkeys(targets + requested))
        item, created = self.store.reserve(snapshot['owner'], {
            'service_pubkey': self.identity.pubkey, 'amount': msat // 1000, 'mint': self.config.mint, 'zap': nostr, 'comment': comment,
            'description': nostr if zap else snapshot['metadata'], 'relays': targets,
        }, zap['id'] if zap else None)
        if not created:
            if item.get('invoice') and item.get('expiry', 0) > time.time() and item['state'] == 'waiting' and not item.get('paid_at'):
                return item['invoice']
            raise ValueError('Zap already submitted or invoice unavailable; create a new zap request')
        await self.create_quote(item)
        return item['invoice']

    async def request_invoice(self, owner, amount, *, request_id=None):
        if not self.config.enabled or not self.config.min_sat <= amount <= self.config.max_sat:
            raise ValueError('Amount is outside the configured receiving limits')
        wallet = self.wallets.store.get(owner)
        if not wallet or wallet['status'] != 'active':
            raise ValueError('Connect an Acorn first')
        self.wallets.relay(wallet['material']['relay'])
        item, created = self.store.reserve(owner, {'service_pubkey': self.identity.pubkey,
            'amount': amount, 'mint': self.config.mint, 'zap': None, 'comment': None,
            'description': 'OakGate cash request', 'relays': []}, request_id=request_id)
        if not created:
            if item.get('invoice') and item['state'] in {'waiting', 'credited', 'complete'}:
                return item
            raise ValueError('Request preparation could not be confirmed')
        await self.create_quote(item)
        return item

    async def create_quote(self, item):
        try:
            async with asyncio.timeout(45):
                item.update(await self.mint.quote(item['mint'], item['amount'], item['description']))
                item['prepared'] = await self.mint.prepare(item)
                item['state'] = 'waiting'
                self.store.save(item)
        except BaseException:
            # No invoice has been returned to a payer yet. Never enqueue an
            # unverified or incompletely persisted quote for settlement.
            item['state'] = 'failed'
            self.store.save(item)
            raise
        return item['invoice']

    async def process(self, payment_id, *, scheduled=False):
        try:
            token = self.store.claim(payment_id, scheduled=scheduled)
        except PaymentBusy:
            return
        item = None
        owner_lease = None
        phase = 'quote_status'
        started = time.monotonic()
        try:
            item = self.store.get(payment_id)
            if item['state'] not in ('waiting', 'credited', 'complete') or (item['state'] == 'complete' and item.get('history_written')):
                return
            # The payment lease protects quote checkpoints. Unpaid checks do
            # not touch wallet funds and must not monopolize the owner lease.
            async with asyncio.timeout(60):
                if not await self.check_paid(item, token):
                    return
                if not item.get('history_written'):
                    phase = 'acorn_credit'
                    owner_lease = self.wallets.store.acquire(item['owner'])
                    try:
                        await self.settle(item, token)
                    finally:
                        self.wallets.store.release(item['owner'], owner_lease)
                        owner_lease = None
                # Credited zaps with durable history are now ready for publication.
                # A completed legacy row needed only a history backfill.
                if not item.get('zap') and item['state'] != 'complete':
                    item['state'] = 'complete'
                    self.store.save(item, token)
        except Busy:
            if item:
                self.store.save(item, token, delay=5)
        except Exception as exc:
            # Never log exception text: mint errors may contain quote secrets,
            # invoices or bearer proofs. The opaque journal id supports diagnosis.
            logger.warning('Payment retry id=%s phase=%s elapsed=%.1fs error_type=%s',
                           payment_id, phase, time.monotonic() - started, type(exc).__name__)
            if item:
                item['retry_count'] = min(int(item.get('retry_count', 0)) + 1, 5)
                self.store.save(item, token, delay=min(30 * 2 ** (item['retry_count'] - 1), 300))
        finally:
            if owner_lease:
                self.wallets.store.release(item['owner'], owner_lease)
            self.store.release(payment_id, token)

    async def check_paid(self, item, token):
        if item['state'] != 'waiting' or item.get('paid_at'):
            return True
        state = await self.mint.state(item)
        item['retry_count'] = 0
        if state.get('state') not in ('PAID', 'ISSUED') and state.get('paid') is not True:
            # Expired quotes remain recoverable, with a much slower poll.
            delay = self.config.poll_seconds if item['expiry'] > time.time() else 3600
            self.store.save(item, token, delay=delay)
            return False
        item['paid_at'] = int(time.time())
        self.store.save(item, token)
        return True

    async def settle(self, item, token):
        wallet_record = self.wallets.store.get(item['owner'])
        if not wallet_record or wallet_record['status'] != 'active':
            raise ValueError('Recipient unavailable')
        material = wallet_record['material']
        self.wallets.relay(material['relay'])
        if item['state'] == 'waiting':
            if 'proofs' not in item:
                item['proofs'] = await self.mint.issue(item)
                self.store.save(item, token)
            if 'proof_event' not in item:
                item['proof_event'] = await self.wallets.backend.payment_proofs(material, item, prepare=True)
                # The exact signed event survives publication/acknowledgment loss.
                self.store.save(item, token)
            if not await self.wallets.backend.payment_proofs(material, item):
                raise RuntimeError('Proof delivery not confirmed')
            item['state'] = 'credited'
            self.store.save(item, token)
        if not item.get('history_written'):
            if 'history_event' not in item:
                item['history_event'] = await self.wallets.backend.payment_history(material, item, prepare=True)
                self.store.save(item, token)
            if not await self.wallets.backend.payment_history(material, item):
                raise RuntimeError('Acorn history delivery not confirmed')
            item['history_written'] = True
            self.store.save(item, token)

    async def publish_zap(self, payment_id, *, scheduled=False):
        try:
            token = self.store.claim(payment_id, publication=True, scheduled=scheduled)
        except PaymentBusy:
            return
        try:
            item = self.store.get(payment_id)
            try:
                async with asyncio.timeout(60):
                    if await self.publish_pending(item, token):
                        item['state'] = 'complete'
                        self.store.save(item, token)
                        return
            except PaymentBusy:
                return
            except Exception as exc:
                logger.warning('Zap receipt retry id=%s error_type=%s', payment_id, type(exc).__name__)
            # Persist separately from settlement failures. Older receipts start
            # at one minute and retain their original event and acknowledgments.
            attempts = min(item.get('zap_retry_count', 0) + 1, 7)
            item['zap_retry_count'] = attempts
            self.store.save(item, token, delay=min(60 * 2 ** (attempts - 1), 3600))
        finally:
            self.store.release(payment_id, token)

    async def publish_pending(self, item, token):
        if 'receipt' not in item:
            item['receipt'] = self.identity.receipt(item)
            item['acknowledged'] = []
            self.store.save(item, token)
        pending = [r for r in item['relays'] if r not in item['acknowledged']]
        for start in range(0, len(pending), 4):
            batch = pending[start:start+4]
            results = await asyncio.gather(*(self.identity.publish_receipt(item, r) for r in batch),
                                           return_exceptions=True)
            item['acknowledged'].extend(r for r, ok in zip(batch, results) if ok is True)
            self.store.save(item, token)
        return len(item['acknowledged']) == len(item['relays'])

    async def _worker(self, *, publication):
        process = self.publish_zap if publication else self.process
        phase = 'zap_receipt' if publication else 'settlement'
        while True:
            try:
                due = self.store.due(publication=publication)
                results = await asyncio.gather(*(process(pid, scheduled=True) for pid in due),
                                               return_exceptions=True)
                for result in results:
                    if isinstance(result, Exception):
                        logger.warning('Payment job retry phase=%s error_type=%s', phase, type(result).__name__)
            except Exception as exc:
                logger.warning('Payment worker retry phase=%s error_type=%s', phase, type(exc).__name__)
            await asyncio.sleep(1)

    async def run(self):
        # The application lifespan cancels and drains both tasks before DB shutdown.
        async with asyncio.TaskGroup() as workers:
            workers.create_task(self._worker(publication=False), name='payment-settlement')
            workers.create_task(self._worker(publication=True), name='zap-publication')


def error(reason):
    return JSONResponse({'status': 'ERROR', 'reason': reason}, headers=HEADERS)


@router.get('/.well-known/lnurlp/{handle}', include_in_schema=False)
async def resolve(request: Request, handle: str):
    service = request.app.state.payments
    if service is None:
        return error('Receiving payments is not configured')
    try:
        return JSONResponse(service.discovery(handle), headers=HEADERS)
    except ValueError:
        return error('Lightning address not found or unavailable')
    except Exception:
        return error('Receiving payments is temporarily unavailable')


@router.get('/lnurl/callback/{token}', include_in_schema=False)
async def callback(request: Request, token: str, amount: str = '', nostr: str | None = None):
    service = request.app.state.payments
    if service is None:
        return error('Receiving payments is not configured')
    if len(request.scope.get('query_string', b'')) > 24576:
        return error('Payment request is too large')
    comment = request.query_params.get('comment')
    if comment is not None and len(comment) > MAX_COMMENT_CHARS:
        return error(f'Payment comments must be {MAX_COMMENT_CHARS} characters or fewer')
    if any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        return error('Duplicate payment parameters')
    try:
        invoice = await service.invoice(token, amount, nostr, comment=comment)
        return JSONResponse({'pr': invoice, 'routes': []}, headers=HEADERS)
    except MintCompatibilityError as exc:
        return error(str(exc))
    except PaymentBusy:
        return error('Too many payment requests; please try again later')
    except (ValueError, InvalidToken):
        return error('Invalid or expired payment request; check the address, amount and zap')
    except Exception:
        return error('Could not create an invoice; please try again shortly')


@router.options('/.well-known/lnurlp/{handle}', include_in_schema=False)
@router.options('/lnurl/callback/{handle}', include_in_schema=False)
async def options(handle: str):
    return Response(headers={**HEADERS, 'Access-Control-Allow-Methods': 'GET, OPTIONS',
                             'Access-Control-Allow-Headers': 'Content-Type'})
