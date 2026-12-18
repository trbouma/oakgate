"""Reviewed, one-shot outgoing payments; all wallet operations use Acorn."""
import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import secrets
import socket
import time
from contextlib import closing
from urllib.parse import urlsplit

import bolt11
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from acorn.safebox_discovery import resolve_safebox_address, SafeboxNotFound, SafeboxDiscoveryError, SafeboxHTTPError, CASH, CLEAR

from app.auth import current_session, error_page
from app.custody import Busy, resolve_wallet_owner
from app.wallet_routes import checked_form
from app.clear_balances import payment_assets
from app.clear_routing import ClearRouteError, clear_availability
from app.payment_diagnostics import payment_failure_reason

router = APIRouter()
logger = logging.getLogger(__name__)


async def public_json(url, params=None, *, body=None, max_bytes=65536, timeout=12):
    """Pin a public DNS result to the TLS connection; never follow redirects."""
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.port not in (None, 443) or parsed.fragment):
        raise ValueError('Unsupported payment endpoint')
    hostname = parsed.hostname.encode('idna').decode()
    async with asyncio.timeout(timeout):
        addresses = await asyncio.get_running_loop().getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        ips = list(dict.fromkeys(row[4][0] for row in addresses))
        if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
            raise ValueError('Payment endpoint must be public')
        target = httpx.URL(url).copy_with(host=ips[0])
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
            async with client.stream('POST' if body is not None else 'GET', target, params=params, json=body, headers={'Host': hostname},
                                     extensions={'sni_hostname': hostname}) as response:
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > max_bytes:
                        raise ValueError('Payment response too large')
                data = json.loads(body)
                if not isinstance(data, dict):
                    raise ValueError('Invalid payment response')
                return data


class PaymentInputError(ValueError):
    """Safe, application-authored payment guidance for display."""


class SendService:
    def __init__(self, wallets, origin, receiver, fetch=public_json, discover=resolve_safebox_address):
        self.wallets, self.origin, self.receiver, self.fetch = wallets, origin, receiver, fetch
        self.discover = discover
        with closing(wallets.store.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            # Legacy interrupted attempts receive a conservative grace period.
            db.execute("UPDATE outgoing_payments SET started_at=? WHERE state='sending' AND started_at IS NULL", (time.time(),))

    async def clear_assets(self, owner):
        record = self.wallets.store.get(owner)
        if not record or record['status'] != 'active':
            return []
        return payment_assets(await self.wallets.clear_balances(record['material']))

    async def prepare(self, owner, address, amount, comment, asset='', expected_pubkey=None, payment_method='auto'):
        if payment_method not in {'auto', 'lightning'}:
            raise PaymentInputError('Choose a valid payment method.')
        if payment_method == 'lightning' and (asset or expected_pubkey is not None):
            raise PaymentInputError('Lightning only requires a payment address and a Cash balance, not a Clear balance or wallet card.')
        if not re.fullmatch(r'[1-9][0-9]{0,15}', amount):
            raise PaymentInputError('Enter a positive whole-number amount.')
        selected = None
        if asset:
            if not getattr(self.wallets.backend, 'clear_sending_available', False):
                raise PaymentInputError('Clear sending is unavailable.')
            selected = next((row for row in await self.clear_assets(owner) if row['id'] == asset), None)
            if selected is None or int(amount) > selected['amount']:
                raise PaymentInputError('The selected Clear balance is unavailable or insufficient.')
        elif int(amount) > 1000000:
            raise PaymentInputError('Enter an amount between 1 and 1,000,000 sats.')
        address = address.strip().lower()
        if len(address) > 254 or not re.fullmatch(r'[a-z0-9_.+-]+@[a-z0-9.-]+', address):
            raise PaymentInputError('Enter a Lightning address such as name@example.com. Website addresses are not supported here.')
        if len(comment) > 255:
            raise PaymentInputError('Keep the comment to 255 characters or fewer.')
        name, domain = address.split('@')
        payment = {'id': secrets.token_urlsafe(24), 'owner': owner, 'address': address,
                   'amount': int(amount), 'comment': comment, 'expires': time.time()+300,
                   'payment_method': payment_method}
        local = domain == urlsplit(self.origin).hostname
        if selected and not local and clear_availability(selected['mint']) == 'instance':
            raise ClearRouteError('This Clear balance is available only within this OakGate instance and cannot be sent outside it. No value was sent.')
        payload = None
        if payment_method == 'auto' and local and self.receiver and self.receiver.available:
            try:
                payload = self.local_directory(name)
                payment['discovery_source'] = 'local-wallet'
            except ValueError:
                pass
        elif payment_method == 'auto' and not local:
            try:
                destination = await self.discover(address)
                capability = CLEAR if selected else CASH
                unit = selected['unit'] if selected else 'sat'
                if destination.supports(capability, unit):
                    descriptor = destination.capabilities[capability]
                    payload = {'names': {name: destination.pubkey},
                               'relays': {destination.pubkey: list(destination.relays)},
                               ('clear' if selected else 'safebox'): {
                                   name: {**descriptor, 'protocols': [capability]}}}
                payment['discovery_source'] = destination.source
            except SafeboxNotFound:
                pass  # Cash may request an invoice; never resolve a social NIP-05 key.
            except SafeboxHTTPError as exc:
                # Ignore the redirect target. Only Cash may try LNURL on the
                # originally entered domain, still subject to invoice review.
                if selected or exc.status_code not in {301, 302, 303, 307, 308}:
                    raise PaymentInputError('Wallet discovery is unavailable or invalid. No payment was sent. Try again later.') from None
            except SafeboxDiscoveryError:
                raise PaymentInputError('Wallet discovery is unavailable or invalid. No payment was sent. Try again later.') from None
        if selected:
            payment.update(self.clear_destination(payload, name, selected))
            self.check_clear_route(payment)
        if payload and not selected:
            names = payload.get('names', {})
            pubkey = names.get(name) if isinstance(names, dict) else None
            descriptors = payload.get('safebox', {})
            descriptor = descriptors.get(name, {}) if isinstance(descriptors, dict) else {}
            advertised = (isinstance(descriptor, dict) and isinstance(descriptor.get('protocols'), list)
                          and 'acorn-ecash-transfer' in descriptor['protocols'])
            relay_map = payload.get('relays', {})
            hints = relay_map.get(pubkey, []) if isinstance(relay_map, dict) and isinstance(pubkey, str) else []
            relay = next((r for r in hints if isinstance(r, str) and r in self.wallets.allowed_relays), None) if isinstance(hints, list) else None
            if (isinstance(pubkey, str) and re.fullmatch(r'[0-9a-fA-F]{64}', pubkey)
                    and relay and advertised
                    and getattr(self.wallets.backend, 'direct_sending_available', False)):
                payment.update(route='ecash', pubkey=pubkey.lower(), relay=relay)
        if expected_pubkey and (payment.get('route') not in {'ecash', 'clear'} or payment.get('pubkey') != expected_pubkey):
            raise PaymentInputError('The card wallet does not match payment discovery. No payment was sent.')
        if payment.get('route') not in {'ecash', 'clear'}:
            metadata = await self.fetch(f'https://{domain}/.well-known/lnurlp/{name}')
            msat = payment['amount'] * 1000
            if (metadata.get('tag') != 'payRequest' or not isinstance(metadata.get('metadata'), str)
                    or not int(metadata.get('minSendable', 0)) <= msat <= int(metadata.get('maxSendable', 0))):
                raise PaymentInputError('The recipient cannot accept this amount.')
            comment_limit = int(metadata.get('commentAllowed') or 0)
            provider_comment = comment if comment_limit > 0 else ''
            if provider_comment and comment_limit < len(provider_comment):
                raise PaymentInputError('This recipient does not support a comment of that length.')
            callback = metadata.get('callback')
            if not isinstance(callback, str):
                raise PaymentInputError('Recipient did not provide a payment endpoint.')
            # public_json validates and pins the callback independently, even
            # when the provider uses a different public hostname.
            params = dict(httpx.URL(callback).params)
            params['amount'] = str(msat)
            params.pop('comment', None)
            if provider_comment:
                params['comment'] = provider_comment
            response = await self.fetch(callback, params)
            invoice = response.get('pr', '')
            if not isinstance(invoice, str) or len(invoice) > 10000:
                raise PaymentInputError('Invalid invoice')
            decoded = bolt11.decode(invoice)
            if decoded.currency != 'bc' or decoded.amount_msat != msat or decoded.date + decoded.expiry <= time.time():
                raise PaymentInputError('Invoice network, amount or expiry does not match the request.')
            payment.update(route='lightning', invoice=invoice,
                           expires=min(payment['expires'], decoded.date + decoded.expiry))
        if payment.get('route') == 'ecash':
            record = self.wallets.store.get(owner)
            if not record or record['status'] != 'active':
                raise PaymentInputError('Connect an Acorn first.')
            payment['fee_quote'] = await self.wallets.backend.quote_ecash_transfer(record['material'], payment['amount'])
        return self.save_prepared(payment)

    def save_prepared(self, payment):
        owner = payment['owner']
        with closing(self.wallets.store.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if payment.get('request_key'):
                row = db.execute('SELECT id FROM outgoing_payments WHERE owner=? AND request_key=?', (owner, payment['request_key'])).fetchone()
                if row:
                    previous = self.get(owner, row['id'])
                    if previous['state'] != 'prepared' or previous['expires'] > time.time():
                        return previous
                    # Refresh an unused expired review with a NEW confirmation ID.
                    # Old tabs must not authorize changed terms; sent/unknown
                    # requests always retain their deduplication reservation.
                    db.execute("UPDATE outgoing_payments SET request_key=NULL WHERE id=? AND state='prepared'", (row['id'],))
            self.check_reviewed_intents(db, owner, payment)
            # An unresolved attempt must be investigated before another payment
            # is prepared; an old confirmation never silently becomes reusable.
            if db.execute("SELECT 1 FROM outgoing_payments WHERE owner=? AND state IN ('sending','unknown')", (owner,)).fetchone():
                raise PaymentInputError('A previous payment needs review. Check Acorn transaction history before sending again.')
            db.execute('INSERT INTO outgoing_payments(id,owner,state,encrypted,created,request_key) VALUES(?,?,?,?,?,?)',
                       (payment['id'], owner, 'prepared', self.wallets.store.cipher.encrypt(json.dumps(payment).encode()), time.time(), payment.get('request_key')))
        return payment

    async def prepare_code(self, owner, code):
        record = self.wallets.store.get(owner)
        if not record or record['status'] != 'active':
            raise PaymentInputError('Connect an Acorn first.')
        payment = await self.review_code(record['material'], code, owner=owner)
        return self.save_prepared(payment)

    async def review_code(self, material, code, *, owner=None):
        # Review only. Creating a normal payment still requires an active owner.
        payment = {'id': secrets.token_urlsafe(24), 'owner': owner, 'comment': '', 'expires': time.time()+300}
        if code.lower().startswith('lightning:'):
            code = code[10:]
        if code.lower().startswith('lnbc'):
            decoded = bolt11.decode(code)
            msat = int(decoded.amount_msat or 0)
            if decoded.currency != 'bc' or not 0 < msat <= 1000000000 or msat % 1000 or decoded.date + decoded.expiry <= time.time():
                raise PaymentInputError('Use an unexpired, fixed whole-satoshi mainnet invoice up to 1,000,000 sats.')
            payment.update(route='lightning', invoice=code, amount=msat//1000,
                request_key='invoice:' + hashlib.sha256(code.lower().encode()).hexdigest(),
                address='Scanned cash invoice', expires=min(payment['expires'], decoded.date+decoded.expiry))
        else:
            try:
                review = await self.wallets.backend.inspect_clear_request(material, code)
            except ValueError as exc:
                # Translate known Acorn validation outcomes without exposing provider text.
                reason = str(exc)
                if reason.startswith(('Your wallet has no matching Clear balance', 'No single Clear keyset')):
                    message = 'This Clear request requires enough of the same mint and unit, including fees. Check your Clear balances.'
                elif reason.startswith('Payment request does not offer'):
                    message = 'This Clear request does not offer a supported wallet delivery method.'
                else:
                    message = 'The Clear request could not be validated. Check its format, amount, mint and delivery route.'
                raise PaymentInputError(message) from None
            # Explicit request keys are wallet destinations, never NIP-05 lookups.
            relays = review.get('relays') or []
            if not relays or any(r not in self.wallets.allowed_relays for r in relays):
                raise PaymentInputError('This request has no approved inbox route.')
            if clear_availability(review['mint']) == 'instance':
                # There is no address binding in a NUT-18 code. Fail closed for
                # Docker/instance mints rather than guessing recipient locality.
                raise PaymentInputError('Use a local receipt address for this instance-only Clear balance.')
            if review.get('single_use'):
                identity = [review['recipient_pubkey'], review.get('payment_request_id') or code]
                payment['request_key'] = 'clear:' + hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            assets = await self.clear_assets(owner) if owner is not None else []
            label = next((a for a in assets if a['mint'].rstrip('/') == review['mint'].rstrip('/') and a['unit'] == review['unit']), {})
            payment.update(route='clear-request', request=code, review=review,
                amount=review['requested_amount'], mint=review['mint'], unit=review['unit'],
                address=review['recipient_pubkey'], display_name=label.get('display_name', review['unit']),
                display_unit=label.get('display_unit', review['unit']),
                proof_amount=review['proof_amount'], receiver_input_fee=review['receiver_input_fee'])
        return payment

    def local_directory(self, name):
        name, pubkey, relay = self.receiver.wallet_destination(name)
        payload = {'names': {name: pubkey}, 'relays': {pubkey: [relay]}}
        for enabled, field, protocol, kind in (
            (self.receiver.cash_available, 'safebox', CASH, 7378),
            (self.receiver.clear_available, 'clear', CLEAR, 7379),
        ):
            if enabled:
                payload[field] = {name: {'protocols': [protocol], 'transports': ['nip59'], 'kinds': [kind]}}
        return payload

    def clear_destination(self, payload, name, asset):
        if not isinstance(payload, dict):
            raise ValueError('Recipient does not advertise Clear support.')
        names, descriptors, relay_map = (payload.get(k, {}) for k in ('names', 'clear', 'relays'))
        if not all(isinstance(v, dict) for v in (names, descriptors, relay_map)):
            raise ValueError('Invalid Clear recipient')
        pubkey, descriptor = names.get(name), descriptors.get(name)
        if not isinstance(pubkey, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', pubkey) or not isinstance(descriptor, dict):
            raise ValueError('Invalid Clear recipient')
        for field, value in (('protocols', 'clear-token-transfer'), ('transports', 'nip59'), ('kinds', 7379)):
            if not isinstance(descriptor.get(field), list) or value not in descriptor[field]:
                raise ValueError('Incompatible Clear recipient')
        units = descriptor.get('units', [])
        if not isinstance(units, list) or (units and asset['unit'] not in units):
            raise ValueError('Recipient does not support this Clear unit')
        hints = relay_map.get(pubkey, [])
        relay = next((v for v in hints if isinstance(v, str) and v in self.wallets.allowed_relays), None) if isinstance(hints, list) else None
        if not relay:
            raise ValueError('No approved relay for this Clear recipient')
        return {'route': 'clear', 'pubkey': pubkey.lower(), 'relay': relay,
                'asset': asset['id'], 'mint': asset['mint'], 'unit': asset['unit'],
                'display_name': asset['display_name'], 'display_unit': asset['display_unit']}

    def check_clear_route(self, payment):
        if clear_availability(payment['mint']) != 'instance':
            return
        name, domain = payment['address'].split('@')
        if domain != urlsplit(self.origin).hostname:
            raise ClearRouteError('This Clear balance is available only within this OakGate instance and cannot be sent outside it. No value was sent.')
        # An address on our domain is insufficient: it must still resolve to
        # the active local Acorn shown at review. Never silently retarget it.
        try:
            if not self.receiver or not self.receiver.clear_available:
                raise ValueError('Receiving unavailable')
            destination = self.clear_destination(self.local_directory(name), name, {**payment, 'id': payment['asset']})
            if destination['pubkey'] != payment['pubkey'] or destination['relay'] != payment['relay']:
                raise ValueError('Recipient changed')
        except ValueError:
            raise ClearRouteError('The local Clear recipient is no longer available as reviewed. No value was sent. Please start again.') from None

    def get(self, owner, payment_id):
        with closing(self.wallets.store.connect()) as db:
            row = db.execute('SELECT * FROM outgoing_payments WHERE id=? AND owner=?', (payment_id, owner)).fetchone()
        if not row:
            raise ValueError('Payment not found')
        payment = json.loads(self.wallets.store.cipher.decrypt(row['encrypted']))
        if payment['owner'] != owner or payment['id'] != payment_id:
            raise ValueError('Payment identity mismatch')
        return {**payment, 'state': row['state'], 'started_at': row['started_at'], 'created': row['created']}

    def review_items(self, owner):
        with closing(self.wallets.store.connect()) as db:
            ids = [r['id'] for r in db.execute("SELECT id FROM outgoing_payments WHERE owner=? AND state IN ('sending','unknown','reviewed') ORDER BY created DESC", (owner,))]
        return [self.get(owner, ident) for ident in ids]

    @staticmethod
    def payment_intents(payment):
        """Conservative duplicate guards, independent of regenerated request IDs."""
        keys = set()
        amount = int(payment['amount'])
        family = 'clear' if payment['route'] in {'clear','clear-request'} else 'cash'
        asset = (payment.get('mint','').rstrip('/'), payment.get('unit','')) if family == 'clear' else ()
        address = str(payment.get('address','')).strip().lower()
        if '@' in address:
            keys.add((family, 'address', address, amount, *asset))
        pubkey = payment.get('pubkey') or payment.get('review',{}).get('recipient_pubkey')
        if pubkey:
            keys.add((family, 'wallet', pubkey.lower(), amount, *asset))
        if payment.get('request_key'):
            keys.add(('request', payment['request_key']))
        if payment.get('invoice'):
            try:
                invoice = bolt11.decode(payment['invoice'])
                payment_hash = invoice.payment_hash
            except Exception:
                payment_hash = hashlib.sha256(payment['invoice'].lower().encode()).hexdigest()
            keys.add(('invoice', payment_hash))
        return keys

    def check_reviewed_intents(self, db, owner, payment):
        requested = self.payment_intents(payment)
        rows = db.execute("SELECT id FROM outgoing_payments WHERE owner=? AND state='reviewed'", (owner,)).fetchall()
        for row in rows:
            if requested & self.payment_intents(self.get(owner, row['id'])):
                raise PaymentInputError('This matches a payment already set aside for review. It cannot be sent again. Open Payment review.')

    def reviewable(self, payment):
        if payment['state'] not in {'sending','unknown'}:
            raise PaymentInputError('This payment is no longer awaiting review.')
        if payment['state'] == 'sending' and (not payment['started_at'] or time.time() < payment['started_at'] + 120):
            raise Busy

    def save_review(self, db, payment, state):
        changed = db.execute("UPDATE outgoing_payments SET state=?,encrypted=? WHERE id=? AND owner=? AND state=?",
            (state, self.wallets.store.cipher.encrypt(json.dumps(payment).encode()), payment['id'], payment['owner'], payment['state'])).rowcount
        if changed != 1:
            raise Busy

    async def check_payment(self, owner, ident):
        self.get(owner, ident)
        lease = self.wallets.store.acquire(owner)
        try:
            payment = self.get(owner, ident)
            self.reviewable(payment)
            record = self.wallets.store.get(owner)
            if not record or record['status'] != 'active':
                raise PaymentInputError('Connect an Acorn first.')
            cards, available = [], False
            try:
                from app.transactions import transaction_cards, clear_transaction_cards
                if payment['route'] in {'clear','clear-request'}:
                    history = await self.wallets.clear_transactions(record['material'])
                    history = [r for r in history if str(r.get('mint','')).rstrip('/') == payment['mint'].rstrip('/') and r.get('unit') == payment['unit']]
                    cards = clear_transaction_cards(history)
                else:
                    cards = transaction_cards(await self.wallets.transactions(record['material']))
                available = True
            except Exception:
                pass  # Missing/unavailable history never proves failure or success.
            payment.update(review_checked_at=time.time(), review_history_available=available)
            with closing(self.wallets.store.connect()) as db, db:
                self.save_review(db, payment, payment['state'])
            return payment, cards, available
        finally:
            self.wallets.store.release(owner, lease)

    def resolve_payment(self, owner, ident, outcome):
        if outcome not in {'received','not-received','uncertain'}:
            raise PaymentInputError('Choose what you learned about the payment.')
        self.get(owner, ident)
        lease = self.wallets.store.acquire(owner)
        try:
            with closing(self.wallets.store.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                payment = self.get(owner, ident)
                if payment['state'] == 'reviewed':
                    return payment
                self.reviewable(payment)
                if not payment.get('review_checked_at'):
                    raise PaymentInputError('Check Acorn history before setting this payment aside.')
                payment.update(reviewed_at=time.time(), review_outcome=outcome)
                self.save_review(db, payment, 'reviewed')
            return self.get(owner, ident)
        finally:
            self.wallets.store.release(owner, lease)

    async def send(self, owner, payment_id):
        self.get(owner, payment_id)  # Authorize before acquiring a wallet lease.
        lease = self.wallets.store.acquire(owner)
        claimed = False
        try:
            payment = self.get(owner, payment_id)
            if payment['state'] != 'prepared':
                return payment
            if (payment['route'] in {'ecash', 'clear'}
                    and payment.get('discovery_source') not in {'safebox-v1', 'local-wallet'}):
                raise PaymentInputError('This payment used retired wallet discovery. Start a new payment.')
            if payment['route'] == 'ecash' and not payment.get('fee_quote'):
                raise PaymentInputError('Start a new payment to review sender-paid mint fees.')
            if payment['expires'] <= time.time():
                raise ValueError('Payment confirmation expired. Start again.')
            record = self.wallets.store.get(owner)
            if not record or record['status'] != 'active':
                raise ValueError('Connect an Acorn first.')
            self.wallets.relay(record['material']['relay'])
            if payment['route'] == 'ecash':
                fresh_quote = await self.wallets.backend.quote_ecash_transfer(record['material'], payment['amount'])
                if fresh_quote != payment['fee_quote']:
                    raise PaymentInputError('Mint fees or wallet funding changed. Start a new payment to review the total.')
            if payment['route'] == 'clear':
                self.check_clear_route(payment)
            with closing(self.wallets.store.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute("SELECT 1 FROM outgoing_payments WHERE owner=? AND state IN ('sending','unknown')", (owner,)).fetchone():
                    raise ValueError('A previous payment needs review before another can be sent.')
                self.check_reviewed_intents(db, owner, payment)
                changed = db.execute("UPDATE outgoing_payments SET state='sending',started_at=? WHERE id=? AND owner=? AND state='prepared'", (time.time(), payment_id, owner)).rowcount
            if not changed:
                return self.get(owner, payment_id)
            claimed = True
            async with asyncio.timeout(60):
                await self.wallets.backend.send_payment(record['material'], payment)
            state = 'sent'
            # A local recipient need not wait for its next regular inbox poll.
            if self.receiver and payment['route'] in {'clear', 'ecash'} and payment['address'].split('@')[1] == urlsplit(self.origin).hostname:
                try:
                    self.receiver.wake(payment['address'].split('@')[0])
                except Exception:
                    logger.warning('Recipient inbox wake deferred to regular polling')
        except BaseException as exc:
            if not claimed:
                raise
            state = 'unknown'
            logger.warning('Outgoing payment needs review payment_id=%s reason=%s error_type=%s',
                           payment_id, payment_failure_reason(exc), type(exc).__name__)
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            if claimed:
                with closing(self.wallets.store.connect()) as db, db:
                    db.execute("UPDATE outgoing_payments SET state=? WHERE id=? AND owner=? AND state='sending'", (locals().get('state', 'unknown'), payment_id, owner))
            self.wallets.store.release(owner, lease)
        return self.get(owner, payment_id)


def render(request, session, payment=None, message=None, status=200, assets=None, selected_asset="", values=None):
    # Pass only display fields, never invoices or encrypted journal contents.
    display = {k: payment[k] for k in ('id', 'address', 'amount', 'route', 'state', 'mint', 'unit', 'display_name', 'display_unit', 'proof_amount', 'receiver_input_fee') if k in payment} if payment else None
    if display is not None and payment.get('fee_quote'):
        display['fee_quote'] = {key: payment['fee_quote'][key] for key in
                               ('recipient_amount', 'total_fee', 'total_amount')}
    return request.app.state.templates.TemplateResponse(request=request, name='send.html',
        context={**session, 'active_page': 'balances', 'payment': display, 'message': message, 'assets': assets or [], 'selected_asset': selected_asset, 'values': values or {}}, status_code=status)


@router.get('/account/send', include_in_schema=False)
async def page(request: Request, payment: str = '', asset: str = ''):
    session = await current_session(request)
    if not session:
        return RedirectResponse('/auth/login', 303)
    service = request.app.state.send
    if not service:
        return error_page(request, 'Payments are not configured.', 503)
    try:
        owner = resolve_wallet_owner(session['user'])
        item = service.get(owner, payment) if payment else None
        assets = await service.clear_assets(owner) if not item else []
        if asset and not item and not any(row['id'] == asset for row in assets):
            return error_page(request, 'This Clear balance is no longer available. Return to Balances and choose an asset again.', 409)
        return render(request, session, item, assets=assets, selected_asset=asset)
    except ValueError:
        return error_page(request, 'Payment not found.', 404)
    except Exception:
        if asset:
            return error_page(request, 'Clear balances are unavailable. Return to Balances and try again.', 503)
        return render(request, session, message='Clear balances are unavailable. Refresh to try again.')


@router.post('/account/send/card-session', include_in_schema=False)
async def card_session(request: Request):
    """Check the original Send form after a native read without preparing a payment."""
    session = await current_session(request)
    if not session:
        return Response(status_code=401)
    await checked_form(request, session)
    return Response(status_code=204)


@router.post('/account/send', include_in_schema=False)
async def prepare(request: Request):
    session = await current_session(request)
    if not session:
        return RedirectResponse('/auth/login', 303)
    form = await checked_form(request, session)
    service = request.app.state.send
    if not service:
        return error_page(request, 'Payments are not configured.', 503)
    owner = resolve_wallet_owner(session['user'])
    record = service.wallets.store.get(owner)
    if not record or record['status'] != 'active':
        return render(request, session, message='Connect an Acorn first.', status=400)
    try:
        async with asyncio.timeout(35):
            address = str(form.get('address', ''))
            expected = None
            if form.get('card_payload'):
                if form.get('payment_method', 'auto') == 'lightning':
                    raise PaymentInputError('Lightning only requires a payment address, not a wallet card.')
                from app import gift_credit
                if gift_credit.is_gift(str(form['card_payload'])):
                    if not gift_credit.enabled(request.app.state):
                        raise PaymentInputError('This is a gift card. Receiving payments is disabled. No payment was sent.')
                    if form.get('comment'):
                        raise PaymentInputError('Remove the comment and scan the gift card again.')
                    try:
                        offer = await gift_credit.review(request, owner, form)
                    except gift_credit.ReviewDeclined as exc:
                        raise PaymentInputError(f'{exc} No payment was sent.') from None
                    except Exception as exc:
                        logger.warning('Gift review failed error_type=%s', type(exc).__name__)
                        raise PaymentInputError('Could not prepare this gift payment. No payment was sent. Check your balance and try again.') from None
                    return request.app.state.templates.TemplateResponse(request=request, name='gift_credit.html',
                        context={**session, 'offer': offer})
                from app.card_payments import resolve_card
                destination = await resolve_card(request, owner, str(form['card_payload']), str(form.get('amount', '')), str(form.get('asset', '')))
                address, expected = destination['address'], destination['pubkey']
            payment = await service.prepare(owner, address, str(form.get('amount', '')), str(form.get('comment', '')), asset=str(form.get('asset', '')), expected_pubkey=expected,
                                            payment_method=str(form.get('payment_method', 'auto')))
        return RedirectResponse('/account/send?payment='+payment['id'], 303)
    except Exception as exc:
        # Preparation has not submitted a payment. Keep the authenticated shell
        # and selected asset; never expose provider responses or decoder errors.
        if isinstance(exc, (PaymentInputError, ClearRouteError)):
            message = str(exc)
            status = 422 if isinstance(exc, ClearRouteError) else 400
        else:
            logger.warning('Payment preparation failed reason=%s error_type=%s',
                           payment_failure_reason(exc), type(exc).__name__)
            message = 'Could not prepare this payment. No payment was sent. Check the Lightning address and amount, or try again shortly.'
            status = 400
        asset = str(form.get('asset', ''))
        try:
            async with asyncio.timeout(5):
                assets = await service.clear_assets(owner)
        except Exception:
            assets = []
        if asset and not any(row['id'] == asset for row in assets):
            assets.append({'id': asset, 'display_name': 'Selected Clear balance unavailable',
                           'amount': 0, 'display_unit': '', 'mint': ''})
        return render(request, session, message=message, status=status,
                      assets=assets, selected_asset=asset,
                      values={k: str(form.get(k, '')) for k in ('address', 'amount', 'comment', 'payment_method')})


@router.post('/account/send/gift', include_in_schema=False)
async def confirm_gift_credit(request: Request):
    from app import gift_credit
    session = await current_session(request)
    if not session:
        return RedirectResponse('/auth/login', 303)
    form = await checked_form(request, session)
    if not gift_credit.enabled(request.app.state):
        return error_page(request, 'Gift payments are disabled. Check payment history before retrying.', 409)
    try:
        result = await gift_credit.confirm(request, resolve_wallet_owner(session['user']), form)
    except Exception:
        result = 'pending'
    return request.app.state.templates.TemplateResponse(request=request, name='gift_credit.html',
        context={**session, 'result': result}, status_code=409 if result == 'pending' else 200)


@router.post('/account/send/confirm', include_in_schema=False)
async def confirm(request: Request):
    session = await current_session(request)
    if not session:
        return RedirectResponse('/auth/login', 303)
    form = await checked_form(request, session)
    service = request.app.state.send
    if not service:
        return error_page(request, 'Payments are not configured.', 503)
    try:
        payment = await service.send(resolve_wallet_owner(session['user']), str(form.get('payment', '')))
        return RedirectResponse('/account/send?payment='+payment['id'], 303)
    except ClearRouteError as exc:
        return error_page(request, str(exc), 422)
    except Busy:
        return render(request, session, message='Your Acorn is busy. Return to this confirmation shortly.', status=409)
    except ValueError:
        return render(request, session, message='This confirmation is unavailable or expired. Check your transactions before starting again.', status=400)
