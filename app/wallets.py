"""Small adapter around the pinned Acorn API."""
import asyncio
import hashlib
import json
import logging
import os
import re
import time
from urllib.parse import urlsplit

import bolt11
from acorn.models import Proof
from acorn.token_codec import decode_cashu_token
from acorn.acorn import Acorn

from app.custody import CustodyStore
from app.record_settings import RecordSettings
from app.clear_balances import ClearLabels
from app.clear_routing import clear_availability
from app.payment_config import DEFAULT_MINT, secure_url

DEFAULT_RELAY = 'wss://spurline.safebox.dev'


class WalletInputError(Exception):
    pass


def normalize_relay(value):
    value = value.strip().rstrip('/')
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != 'wss' or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment or parsed.port not in (None, 443)):
            raise ValueError
    except ValueError:
        raise WalletInputError('Use a secure bootstrap relay URL beginning with wss://.') from None
    return value


class RecordReadLogger(logging.LoggerAdapter):
    def warning(self, msg, *args, **kwargs):
        # The pinned Acorn reader reports failures here and otherwise returns an
        # empty list. Surface an unavailable state instead of an empty wallet.
        if str(msg).startswith('op=get_user_records status=') and any(
            state in str(msg) for state in ('query_failed', 'decrypt_failed', 'unwrap_failed')
        ):
            raise RuntimeError('Records unavailable')
        super().warning(msg, *args, **kwargs)


class AcornBackend:
    def __init__(self, mint=DEFAULT_MINT):
        self.mint = secure_url(mint, 'https')
        self.record_settings = RecordSettings()

    def wallet(self, material):
        return self._new_wallet(material, Acorn)

    def application_records(self, material, app_id, account_ref):
        wallet = self.wallet(material)
        if wallet.public_identity()['npub'] != material['npub']:
            raise WalletInputError('Wallet identity mismatch')
        return wallet.app_records(app_id, account_ref)

    def gift_payer(self, material):
        from app.gift_payer import GiftPayer
        return self._new_wallet(material, GiftPayer)

    def _new_wallet(self, material, wallet_type):
        wallet = wallet_type(nsec=material['nsec'], home_relay=material['relay'],
                       relays=[material['relay']], mints=[self.mint], logging_level=logging.CRITICAL + 1,
                       blossom_home_server=self.record_settings.blossom,
                       blossom_xfer_server=self.record_settings.transfer_server)
        # Acorn declares these mutable defaults on the class; isolate each user.
        wallet.known_mints = {}
        wallet.user_records = []
        return wallet

    def default_handle(self, material, *, attempt=0):
        wallet = self.wallet(material)
        method = getattr(wallet, 'default_handle', None)
        if not callable(method):
            raise WalletInputError('Default handles need the updated safebox-acorn dependency. Update Acorn and retry setup.')
        return method(attempt=attempt)

    def public_identity(self, material):
        return self.wallet(material).public_identity()

    @property
    def messaging_available(self):
        return all(callable(getattr(Acorn, name, None)) for name in
                   ('send_wallet_message', 'get_wallet_messages'))

    async def wallet_messages(self, material, resolver):
        return await self.wallet(material).get_wallet_messages(limit=50, resolver=resolver)

    async def send_wallet_message(self, material, destination, message, sender):
        return await self.wallet(material).send_wallet_message(
            destination['pubkey'], message, relays=destination['relays'], sender=sender)

    @property
    def ecash_receiving_available(self):
        return all(callable(getattr(Acorn, method, None)) for method in
                   ('sweep_ecash_transfers', 'reconcile_continuity_receipts'))

    inbox_phases = True

    async def discover_ecash(self, material):
        return await self.wallet(material).sweep_ecash_transfers(
            relays=[material['relay']], finalize=False, limit=100, max_pages=10)

    async def settle_ecash(self, material):
        result = await self.wallet(material).reconcile_continuity_receipts()
        # Acorn retains unavailable-mint receipts as pending rather than raising.
        # Translate that result into the receiver's persistent retry schedule.
        return {**result, 'retry_pending': bool(result.get('pending_count'))}

    async def receive_ecash(self, material):
        # Compatibility wrapper; background jobs run these phases separately.
        received = await self.discover_ecash(material)
        finalized = await self.settle_ecash(material)
        return {'received': received, 'finalized': finalized}

    @property
    def clear_receiving_available(self):
        return all(callable(getattr(Acorn, method, None)) for method in
                   ('sweep_clear_transfers', 'get_clear_receipts', 'accept_pending_clear_receipt'))

    async def discover_clear(self, material):
        # This call persists receipts: never wrap it in a short read timeout.
        result = await self.wallet(material).sweep_clear_transfers(
            relays=[material['relay']], limit=100, max_pages=10)
        if isinstance(result, dict) and result.get('failed'):
            raise RuntimeError('Clear discovery has pending failures')
        return result

    async def _background_clear_states(self, mint, ys):
        if (clear_availability(mint) != 'across-networks'
                or urlsplit(mint).port not in (None, 443)):
            raise ValueError('No public Clear status endpoint')
        return await self._fetch_token_states(mint, ys)

    async def settle_clear(self, material, batch_size=1):
        wallet = self.wallet(material)
        pending = await wallet.get_clear_receipts(status='pending')
        pending = sorted(pending, key=lambda row: str(row['event_id']))
        offset = (int(time.time()) // 30 * batch_size) % len(pending) if pending else 0
        batch = (pending[offset:] + pending[:offset])[:batch_size]
        accepted = 0
        failed = False
        for receipt in batch:
            started = time.monotonic()
            status = 'error'
            try:
                result = await wallet.accept_pending_clear_receipt(
                    receipt['event_id'], background_fetch_states=self._background_clear_states)
                if result.get('accepted'):
                    accepted += 1
                    status = 'complete'
                else:
                    # Preserve the durable receipt and use the usual inbox backoff.
                    failed = True
                    status = 'deferred_spent' if result.get('token_status') == 'SPENT' else 'deferred'
            except Exception as exc:
                failed = True
                logging.getLogger(__name__).warning(
                    'Clear receipt pending error_type=%s', type(exc).__name__)
            finally:
                logging.getLogger(__name__).warning(
                    'Acorn inbox phase=clear_receipt status=%s elapsed=%.3fs',
                    status, time.monotonic() - started)
        return {'accepted_count': accepted, 'retry_pending': failed}

    async def receive_clear(self, material):
        await self.discover_clear(material)
        return await self.settle_clear(material, batch_size=2)

    @property
    def clear_sending_available(self):
        return callable(getattr(Acorn, 'send_clear_transfer', None))

    @property
    def direct_sending_available(self):
        return callable(getattr(Acorn, 'send_ecash_transfer', None))

    async def quote_ecash_transfer(self, material, amount):
        wallet = self.wallet(material)
        if not callable(getattr(wallet, 'quote_ecash_transfer', None)):
            raise WalletInputError('Sender-paid mint fees need the updated Acorn dependency.')
        await wallet.load_data(force_profile_creation=False)
        return await wallet.quote_ecash_transfer(amount)

    async def quote_token(self, material, amount, asset=None):
        """Bind the requested bearer face value to an Acorn funding quote."""
        wallet = self.wallet(material)
        if asset:
            quote = await wallet.quote_clear_funding(asset['mint'], asset['unit'], amount, max_fee=0)
            if quote.token_amount != amount or quote.sender_fee or quote.receiver_fee:
                raise ValueError('Clear token requires a zero-fee mint')
            return {'mint': quote.mint, 'unit': quote.unit, 'input_keyset': quote.input_keyset,
                    'output_keyset': quote.output_keyset, 'token_amount': amount,
                    'sender_fee': 0, 'receiver_fee': 0, 'total_amount': amount}

        await wallet.load_data(force_profile_creation=False)
        # Acorn quotes net receipts. Start with the usual one-sat redemption
        # fee, then adjust to the mint's quote. Never round the token up.
        net = max(1, amount - 1)
        seen = set()
        while net > 0 and net not in seen and len(seen) < 4:
            seen.add(net)
            quote = await wallet.quote_ecash_transfer(net)
            if quote['token_amount'] == amount:
                return quote
            net = amount - quote['receiver_fee']
        raise ValueError('No exact token quote')

    async def issue_token(self, material, payment):
        wallet = self.wallet(material)
        quote = payment['token_quote']
        if payment['route'] == 'clear-token':
            result = await wallet.export_clear_token(
                mint=payment['mint'], unit=payment['unit'], amount=payment['amount'],
                keyset=quote['input_keyset'], memo='Cashu token')
            return result['token']
        if payment['route'] != 'cash-token':
            raise ValueError('Invalid token route')
        await wallet.load_data(force_profile_creation=False)
        return await wallet.issue_token(quote['recipient_amount'], comment='Cashu token', fee_quote=quote)

    async def inspect_clear_request(self, material, code):
        return await self.wallet(material).inspect_payment_request(code)

    async def create_clear_request(self, material, amount, asset, description):
        wallet = self.wallet(material)
        import inspect
        if 'encoding' not in inspect.signature(wallet.create_payment_request).parameters:
            raise WalletInputError('Clear request creation needs the updated safebox-acorn dependency with CREQB support.')
        # Advertise exactly the inbox polled by OakGate's durable receiver.
        return wallet.create_payment_request(amount, unit=asset['unit'], mint=asset['mint'],
            description=description or 'Clear payment', single_use=True, relays=[material['relay']], encoding='B')

    async def clear_request_status(self, material, item):
        wallet = self.wallet(material)
        receipts = await wallet.get_clear_receipts()
        accepted = {r['event_id'] for r in receipts if r.get('status') == 'accepted'
            and r.get('payment_request_id') == item['request_id']
            and (r.get('mint') or ((r.get('mints') or [''])[0])).rstrip('/') == item['mint'].rstrip('/')
            and r.get('unit') == item['unit']}
        if not accepted:
            def matches(receipt):
                return (receipt.get('payment_request_id') == item['request_id']
                    and (receipt.get('mint') or ((receipt.get('mints') or [''])[0])).rstrip('/') == item['mint'].rstrip('/')
                    and receipt.get('unit') == item['unit']
                    and int(receipt.get('amount') or 0) >= item['amount'])
            if any(matches(r) for r in receipts if r.get('status') == 'pending'):
                return 'detected'
            # Read-only Acorn preview: no cursor advancement, receipt write,
            # mint redemption or wallet mutation in the HTTP polling request.
            preview = await wallet.sweep_clear_transfers(
                relays=[material['relay']], since=max(0, int(item.get('created_at', 0)) - 60),
                preview_only=True, advance_cursor=False, limit=100, max_pages=10)
            return 'detected' if any(matches(r) for r in preview.get('previewed', [])) else 'pending'
        history = await wallet.get_clear_transaction_history()
        credits = {row['source_event']: int(row.get('amount') or 0) for row in history
            if row.get('source_event') in accepted and row.get('direction') == 'in'
            and row.get('operation') == 'accept' and row.get('unit') == item['unit']
            and str(row.get('mint') or '').rstrip('/') == item['mint'].rstrip('/')}
        amount = sum(credits.values())
        return 'complete' if amount >= item['amount'] else 'review'

    async def inspect_scanned_record(self, material, code, presentation=False, recipient_pubkey=None):
        wallet = self.wallet(material)
        method = wallet.inspect_record_presentation if presentation else wallet.inspect_record_transfer
        return await method(code, allowed_servers=list(self.record_settings.allowed_servers),
            **({"recipient_pubkey": recipient_pubkey} if recipient_pubkey is not None and not presentation else {}))

    async def record_exists(self, material, label):
        wallet = self.wallet(material)
        if not callable(getattr(wallet, 'record_exists', None)):
            raise WalletInputError('Record receipt needs the updated Acorn dependency.')
        # Exact home-relay lookup is independent of the bounded record listing.
        # Errors propagate: an unavailable relay must never mean an unused label.
        return await wallet.record_exists(label, record_kind=37375, relays=[material['relay']])

    async def accept_scanned_record(self, material, code, label=None):
        if not label or await self.record_exists(material, label):
            raise WalletInputError('The destination label already exists or is missing; nothing was overwritten.')
        return await self.wallet(material).accept_record_transfer(code, record_name=label,
            allowed_servers=list(self.record_settings.allowed_servers))

    @staticmethod
    def inspect_scanned_token(code):
        """Read unverified face value using Acorn's codec, without mint or wallet I/O."""
        token = decode_cashu_token(code)
        mints = token.get_mints()
        proofs = token.get_proofs()
        if (len(mints) != 1 or any(not group.mint or not group.proofs for group in token.token)
                or not 1 <= len(proofs) <= 4096
                or any(p.amount <= 0 or not p.secret or not p.C or not p.id for p in proofs)
                or len({p.secret for p in proofs}) != len(proofs)):
            raise ValueError('Invalid token contents')
        mint = mints[0]
        # Older cashuA tokens omit the unit. Acorn defaults those to sats.
        unit = 'sat' if token.unit is None else token.unit
        if unit != 'sat' and not re.fullmatch(r'cmu-[A-Za-z0-9._-]{1,124}', unit):
            raise ValueError('Unsupported token unit')
        if (not mint.isascii() or not mint.isprintable() or ' ' in mint or '\\' in mint
                or len(mint) > 2048):
            raise ValueError('Invalid token mint')
        parsed = urlsplit(mint)
        if (not parsed.hostname or parsed.scheme not in ('https', 'http') or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError('Invalid token mint')
        if unit == 'sat':
            secure_url(mint, 'https')
        return {'mint': mint, 'amount': token.get_amount(), 'unit': unit}

    @staticmethod
    async def _fetch_token_states(mint, ys):
        from app.send import public_json
        return await public_json(secure_url(mint, 'https') + '/v1/checkstate',
                                 body={'Ys': ys}, timeout=5, max_bytes=1024 * 1024)

    async def accept_scanned_token(self, material, code, *, background_recovery=False):
        info = self.inspect_scanned_token(code)
        wallet = self.wallet(material)
        cash = info['unit'] == 'sat'
        if cash:
            await wallet.load_data(force_profile_creation=False)
            # An arbitrary issuer must not be able to inflate the Cash balance.
            trusted = {self.mint, *(url.rstrip('/') for url in wallet.known_mints.values() if url)}
            if info['mint'].rstrip('/') not in trusted:
                raise WalletInputError('Unknown Cash mint')

        # Keep instance-only Clear routes on Acorn's existing path. Never
        # introduce a new outbound request to a private endpoint from a QR.
        if cash or (clear_availability(info['mint']) == 'across-networks'
                    and urlsplit(info['mint']).port in (None, 443)):
            try:
                state = await Acorn.check_token_status(code, fetch_states=self._fetch_token_states)
            except Exception:
                state = 'UNAVAILABLE'
            if state != 'UNSPENT':
                # A previous swap may have succeeded before its replacement
                # proofs reached the relay. Never stage a second receipt.
                prior = None if cash else await wallet.get_pasted_clear_receipt(code)
                if not prior:
                    return {'accepted': False, 'token_status': state}
                if background_recovery and prior.get('status') == 'pending':
                    # The inbox already retries this receipt under its own lease.
                    # Don't compete with it or time out on relay propagation.
                    status = 'SPENT_RECEIPT' if state == 'SPENT' else 'RECOVERY'
                    return {'accepted': False, 'token_status': status}
                try:
                    return await wallet.accept_pending_clear_receipt(prior['event_id'])
                except Exception:
                    return {'accepted': False, 'token_status': 'RECOVERY'}

        if cash:
            _, amount = await wallet.accept_token(code)
            return {'accepted': 0 < amount <= info['amount'], 'amount': amount}
        receipt = await wallet.stage_pasted_clear_token(code)
        return await wallet.accept_pending_clear_receipt(receipt['event_id'])

    async def send_payment(self, material, payment):
        return await self._send_payment(self.wallet(material), payment)

    async def send_gift_payment(self, payer, payment):
        from app.gift_payer import GiftPayer
        if not isinstance(payer, GiftPayer) or not payer.budget or payment['route'] not in ('lightning', 'clear-request'):
            raise ValueError('Reserved gift payment required')
        return await self._send_payment(payer, payment, evidence=True)

    async def _send_payment(self, wallet, payment, *, evidence=False):
        if payment['route'] == 'clear-request':
            fresh = await wallet.inspect_payment_request(payment['request'])
            for key in ('mint', 'unit', 'keyset', 'requested_amount', 'proof_amount', 'recipient_pubkey', 'relays'):
                if fresh.get(key) != payment['review'].get(key):
                    raise ValueError('Clear request terms changed; payment was not sent')
            result = await wallet.send_payment_request(payment['request'], memo='Paid from OakGate')
            if not isinstance(result, dict) or result.get('status') != 'OK':
                raise RuntimeError('Clear request outcome unresolved')
            if evidence:
                return result
            return {'event_id': result.get('event_id')}
        if payment['route'] == 'clear':
            result = await wallet.send_clear_transfer(
                amount=payment['amount'], recipient=payment['pubkey'],
                mint=payment['mint'], unit=payment['unit'],
                relay=payment['relay'], comment=payment['comment'])
            if not isinstance(result, dict) or result.get('status') != 'OK':
                raise RuntimeError('Clear transfer outcome unresolved')
            return {'event_id': result.get('event_id')}
        await wallet.load_data(force_profile_creation=False)
        if payment['route'] == 'ecash':
            result = await wallet.send_ecash_transfer(
                amount=payment['amount'], recipient=payment['pubkey'],
                relay=payment['relay'], comment=payment['comment'], nonce=payment['id'],
                fee_quote=payment['fee_quote'])
            if not isinstance(result, dict) or result.get('status') != 'OK':
                raise RuntimeError('Transfer outcome unresolved')
            return {'event_id': result.get('event_id')}
        result = await wallet.pay_multi_invoice(payment['invoice'], comment=payment['comment'])
        if evidence:
            return {'payment_hash': result[2], 'fee': int(result[1])}
        return {'payment_hash': result[2]}

    async def payment_proofs(self, material, item, *, prepare=False):
        wallet = self.wallet(material)
        proofs = [Proof(**p) for p in item['proofs']]
        wallet.known_mints = {proof.id: item['mint'] for proof in proofs}
        if prepare:
            events = await wallet.add_proofs_obj(proofs, prepare_only=True)
            return events[0]
        await wallet.add_proofs_obj(proofs, prepared_events=[item['proof_event']], verify=True)
        return True

    async def payment_history(self, material, item, *, prepare=False):
        wallet = self.wallet(material)
        comment = item.get('comment')
        if not comment and item.get('zap'):
            comment = json.loads(item['zap']).get('content')
        result = await wallet.add_tx_history(
            tx_type='C', amount=item['amount'],
            comment=comment or ('Nostr zap received' if item.get('zap') else 'Lightning payment received'),
            invoice=item['invoice'], payment_hash=bolt11.decode(item['invoice']).payment_hash,
            description_hash=f"cashu-mint:{item['mint']}:{item['quote']}",
            created_at=item['paid_at'], use_wallet_balance=False, prepare_only=prepare,
            prepared_event=None if prepare else item['history_event'], verify=True)
        return result if prepare else True


    async def prepare(self, relay):
        material = {**Acorn.generate_recovery_material(strength=256), 'relay': relay}
        wallet = self.wallet(material)
        # Let Acorn construct its native metadata, but save it durably before
        # publishing. Retrying reuses this payload, including the generated nut key.
        async def capture(label, label_info, **kwargs):
            material['initial_wallet_info'] = label_info
            return {}
        wallet.set_wallet_info = capture
        await wallet.create_instance(seed_phrase=material['phrase'])
        return material

    def recover(self, phrase, relay, legacy=False):
        phrase = ' '.join(phrase.strip().split())
        if len(phrase) > 512:
            raise WalletInputError('Check the recovery phrase and its word order.')
        try:
            material = Acorn.recover_material(phrase, legacy=legacy)
        except (ValueError, TypeError):
            raise WalletInputError('Check the recovery phrase and its word order.') from None
        return {**material, 'relay': relay}

    async def initialize(self, material):
        wallet = self.wallet(material)
        existing = await wallet.get_wallet_info(label='wallet')
        if existing is None:
            await wallet.set_wallet_info(label='wallet', label_info=material['initial_wallet_info'], verify=True)
        # A publish acknowledgment alone does not establish a usable wallet.
        await wallet.load_data()
        return self.cash(wallet)

    async def balance(self, material):
        wallet = self.wallet(material)
        await wallet.load_data(force_profile_creation=False)
        return self.cash(wallet)

    async def clear_balances(self, material):
        wallet = self.wallet(material)
        return await wallet.get_clear_balances()

    async def clear_transactions(self, material):
        history = await self.wallet(material).get_clear_transaction_history()
        if not isinstance(history, list):
            raise ValueError('Invalid Clear transaction history')
        return history

    async def transactions(self, material):
        wallet = self.wallet(material)
        history = await wallet.get_tx_history()
        if not isinstance(history, list):
            raise ValueError('Invalid transaction history')
        return history

    async def records(self, material):
        # Selection requires a complete scan, not a single relay-limited batch.
        # Use the same metadata/ref format as the Records browser.
        rows = {}
        cursor = None
        visited = set()
        async with asyncio.timeout(40):
            for _ in range(100):
                page = await self.records_page(material, cursor)
                for row in page['records']:
                    rows[row['ref']] = row
                cursor = page['next_cursor']
                if cursor is None:
                    return sorted(rows.values(), key=lambda row: (-row['timestamp'], row['label']))
                if cursor in visited:
                    raise ValueError('Record discovery cursor did not advance')
                visited.add(cursor)
        raise ValueError('Record discovery exceeded its page budget')

    @staticmethod
    def record_ref(record):
        # Opaque URL identifier; labels and contents stay out of request URLs.
        identity = record.get('id') or json.dumps([record.get('tag'), record.get('timestamp')])
        return hashlib.sha256(str(identity).encode()).hexdigest()

    async def records_page(self, material, cursor=None):
        wallet = self.wallet(material)
        page = await wallet.get_user_records_page(page_size=100, cursor=cursor, relay=material['relay'])
        rows = []
        for record in page['records']:
            tag = record.get('tag')
            label = tag[0] if isinstance(tag, list) and tag else tag
            event_id = record.get('id')
            if not isinstance(label, str) or not isinstance(event_id, str) or not re.fullmatch('[a-f0-9]{64}', event_id):
                raise ValueError('Invalid Acorn record metadata')
            rows.append({'label':label, 'timestamp':int(record.get('timestamp',0)), 'ref':event_id})
        return {'records':rows, 'next_cursor':page['next_cursor']}

    async def record_detail(self, material, reference):
        if not isinstance(reference, str) or not re.fullmatch('[a-f0-9]{64}', reference):
            return None
        wallet = self.wallet(material)
        # Acorn authorizes the event against this wallet and excludes internal state.
        record = await wallet.get_user_record(event_id=reference, relay=material['relay'])
        if record is None:
            # Previously issued URLs hash the event ID. Retain them without the
            # legacy 1,024-record ceiling; never use the internal-capable reader.
            cursor = None
            visited = set()
            for _ in range(200):
                page = await wallet.get_user_records_page(page_size=100, cursor=cursor, relay=material['relay'])
                candidate = next((r for r in page['records'] if self.record_ref(r)==reference), None)
                if candidate is not None:
                    record = await wallet.get_user_record(event_id=candidate['id'], relay=material['relay'])
                    break
                cursor = page['next_cursor']
                if cursor is None:
                    return None
                if cursor in visited:
                    raise ValueError('Record discovery cursor did not advance')
                visited.add(cursor)
            else:
                raise ValueError('Legacy record lookup exceeded its page budget; open Records again')
        if record is None:
            return None
        tag = record.get('tag')
        label = tag[0] if isinstance(tag, list) and tag else tag
        if not isinstance(label, str) or not label.strip():
            return None
        payload = record.get('payload', record.get('content', ''))
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
        return {'label': label, 'contents': text, 'has_blob': bool(record.get('blobsha256') or record.get('blobref')),
                'blob_type': record.get('effective_mime') or record.get('blobtype'), 'origsha256': record.get('origsha256'),
                'payload': payload, 'record_type': record.get('type', 'generic')}

    async def record_blob(self, material, reference):
        # Reauthorize the opaque reference against this Acorn on every request.
        detail = await self.record_detail(material, reference)
        if not detail or not detail.get('has_blob'):
            return None
        wallet = self.wallet(material)
        media_type, data = await wallet.get_record_blobdata(
            record_name=detail['label'], record_kind=37375, public_only=True)
        if not data:
            return None
        if len(data) > 25 * 1024 * 1024:
            raise ValueError('Record file is too large')
        return detail, media_type, data

    @property
    def record_workflows_available(self):
        return getattr(Acorn, 'record_workflows_version', 0) >= 1

    async def create_record(self, material, label, payload, attachment=None, media_type=None):
        wallet = self.wallet(material)
        if not callable(getattr(wallet, 'record_exists', None)):
            raise WalletInputError('Record creation needs the updated Acorn dependency.')
        phase = 'label_lookup'
        started = time.monotonic()
        try:
            if await wallet.record_exists(label, record_kind=37375):
                raise WalletInputError('A record with this label already exists. Choose another label or edit the existing record.')
            phase = 'attachment_and_record_save' if attachment else 'record_save'
            return await wallet.put_record(label, payload, record_type='generic',
                record_kind=37375, return_result=True, blob_data=attachment, blob_type=media_type)
        except WalletInputError:
            raise
        except Exception as exc:
            response = getattr(exc, 'response', None)
            status = getattr(response, 'status_code', None)
            logging.getLogger(__name__).warning(
                'Record creation failed phase=%s elapsed=%.1fs error_type=%s http_status=%s',
                phase, time.monotonic() - started, type(exc).__name__,
                status if isinstance(status, int) else 'unknown')
            raise
        except asyncio.CancelledError:
            logging.getLogger(__name__).warning('Record creation interrupted phase=%s elapsed=%.1fs',
                phase, time.monotonic() - started)
            raise

    async def update_record(self, material, reference, payload, attachment=None, media_type=None, explicit_label=None):
        detail = await self.record_detail(material, reference)
        if detail is None:
            raise WalletInputError('This record changed. Reload Records before editing again.')
        from app.record_labels import updated_record_label
        label = updated_record_label(detail, payload, attachment, explicit_label)
        wallet = self.wallet(material)
        if label == detail['label']:
            return await wallet.put_record(label, payload, record_type=detail.get('record_type','generic'),
                record_kind=37375, preserve_existing_blob=True, return_result=True,
                blob_data=attachment, blob_type=media_type)
        if await wallet.record_exists(label, record_kind=37375):
            raise WalletInputError('The destination label already exists; nothing was overwritten.')
        if detail.get('has_blob') and attachment is None:
            original = await self.record_blob(material, reference)
            if not original:
                raise WalletInputError('The original attachment could not be preserved.')
            _, media_type, attachment = original
        result = await wallet.put_record(label, payload, record_type=detail.get('record_type','generic'),
            record_kind=37375, return_result=True, blob_data=attachment, blob_type=media_type)
        # Preserve the old record unless the new one is confirmed. All mutations
        # stay in Acorn. A cleanup failure retains both; never repeat automatically.
        if not isinstance(result, dict) or result.get('verified') is not True:
            return {'verified':False}
        removed = await wallet.delete_record(label=detail['label'], record_kind=37375,
            relays=[material['relay']], delete_blob=False)
        return {'verified': isinstance(removed,dict) and removed.get('status')=='DELETE_REQUESTED'
                and material['relay'] in (removed.get('hidden_on') or []), 'label':label}

    async def delete_record(self, material, reference):
        # Reauthorize the exact record under the caller's wallet lease.
        detail = await self.record_detail(material, reference)
        if detail is None:
            raise WalletInputError('This record changed. Reload Records before deleting.')
        relays = [material['relay']]
        result = await self.wallet(material).delete_record(
            label=detail['label'], record_kind=37375, relays=relays, delete_blob=False)
        # NIP-09 is advisory. Only confirm removal from the requested relay,
        # never claim erasure of all copies or delete shared attachment blobs.
        verified = (isinstance(result, dict) and result.get('status') == 'DELETE_REQUESTED'
                    and set(relays).issubset(set(result.get('hidden_on') or [])))
        return {'verified': verified}

    async def create_record_capability(self, material, reference, purpose, originator_handle=None):
        detail = await self.record_detail(material, reference)
        if detail is None:
            raise WalletInputError('This record changed. Reload Records and try again.')
        wallet = self.wallet(material)
        method = wallet.create_record_presentation if purpose == 'present' else wallet.create_record_transfer
        return await method(detail['label'], expires_in=120,
                            blossom_transfer_server=self.record_settings.transfer_server, public_only=True,
                            originator_handle=originator_handle)

    async def stop_record_capability(self, material, descriptor):
        return await self.wallet(material).delete_record_transfer(descriptor,
            allowed_servers=[self.record_settings.transfer_server])

    @staticmethod
    def cash(wallet):
        # load_data reads cash proofs; Clear balances remain separate.
        amount = wallet.get_balance()
        if not isinstance(amount, int) or amount < 0:
            raise ValueError('Invalid balance')
        return amount


class WalletService:
    def __init__(self, store, backend=None, default_relay=DEFAULT_RELAY, allowed_relays=None):
        self.store = store
        self.backend = backend or AcornBackend()
        self.clear_labels = ClearLabels()
        self.default_relay = normalize_relay(default_relay)
        self.allowed_relays = {normalize_relay(v) for v in (allowed_relays or [default_relay])}
        if self.default_relay not in self.allowed_relays:
            raise ValueError('Default bootstrap relay must be allowed')

    def relay(self, value):
        relay = normalize_relay(value)
        # Only operator-approved endpoints can receive server-originated requests.
        if relay not in self.allowed_relays:
            raise WalletInputError('This bootstrap relay is not enabled by the OakGate operator.')
        return relay

    def application_records(self, owner, collection):
        record = self.store.get(owner)
        if not record or record['status'] != 'active':
            raise WalletInputError('Wallet unavailable')
        material = record['material']
        if hashlib.sha256(material['npub'].encode()).hexdigest() != collection.wallet_id:
            raise WalletInputError('Wallet identity mismatch')
        self.relay(material['relay'])
        return self.backend.application_records(material, collection.app_id, collection.account_ref)

    async def balance(self, material):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.balance(material), timeout=40)

    async def clear_balances(self, material):
        self.relay(material['relay'])
        balances = await asyncio.wait_for(self.backend.clear_balances(material), timeout=40)
        return await self.clear_labels.resolve(balances)

    def recovery_details(self, material):
        """Disclose only material that Acorn verifies restores this identity."""
        relay = self.relay(material['relay'])
        phrase, legacy = material.get('phrase'), material.get('legacy')
        if not isinstance(phrase, str) or not phrase.strip() or type(legacy) is not bool:
            raise ValueError('Recovery material is incomplete')
        recovered = self.backend.recover(phrase, relay, legacy=legacy)
        if self.backend.public_identity(recovered) != self.backend.public_identity(material):
            raise ValueError('Recovery material does not match this Acorn')
        return {'phrase': ' '.join(phrase.split()), 'relay': relay, 'legacy': legacy}

    async def clear_transactions(self, material):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.clear_transactions(material), timeout=40)

    async def transactions(self, material):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.transactions(material), timeout=40)

    async def records_page(self, material, cursor=None):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.records_page(material, cursor), timeout=40)

    async def records(self, material):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.records(material), timeout=40)

    async def record_exists(self, material, label):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.record_exists(material, label), timeout=40)

    async def record_detail(self, material, reference):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.record_detail(material, reference), timeout=40)

    async def record_blob(self, material, reference):
        self.relay(material['relay'])
        return await asyncio.wait_for(self.backend.record_blob(material, reference), timeout=40)

    async def record_action(self, material, action, *args):
        self.relay(material['relay'])
        if action not in {'create_record', 'update_record', 'delete_record', 'create_record_capability', 'stop_record_capability'}:
            raise ValueError('Unknown record action')
        return await asyncio.wait_for(getattr(self.backend, action)(material, *args), timeout=60)

    async def initialize(self, owner):
        token = self.store.acquire(owner)
        active = False
        try:
            record = self.store.get(owner)
            self.relay(record['material']['relay'])
            if record['status'] == 'active':
                return
            # Persist the public-key-derived handle before relay setup so a
            # retry keeps the same preference and never replaces a custom one.
            self.store.ensure_default_handle(owner,
                lambda *, attempt: self.backend.default_handle(record['material'], attempt=attempt))
            await asyncio.wait_for(self.backend.initialize(record['material']), timeout=40)
            active = True
        finally:
            self.store.release(owner, token, active=active)


def configured_service(*, sync_handles=True):
    key = os.getenv('OAKGATE_CUSTODY_KEY', '').strip()
    if not key or key.startswith('<'):
        return None
    mode = os.getenv('OAKGATE_WALLET_RESOLUTION', 'compare').strip()
    if mode not in ('compare', 'explicit'):
        raise ValueError('Invalid OAKGATE_WALLET_RESOLUTION')
    return WalletService(
        CustodyStore(os.getenv('OAKGATE_DATA_DIR', '.oakgate'), key,
                    database_url=os.getenv('OAKGATE_DATABASE_URL') or None,
                    explicit_bindings=mode == 'explicit', sync_handles=sync_handles),
        backend=AcornBackend(os.getenv('OAKGATE_BOOTSTRAP_MINT', DEFAULT_MINT)),
        default_relay=os.getenv('OAKGATE_BOOTSTRAP_RELAY', DEFAULT_RELAY),
        allowed_relays=[r.strip() for r in os.getenv('OAKGATE_ALLOWED_RELAYS', os.getenv('OAKGATE_BOOTSTRAP_RELAY', DEFAULT_RELAY)).split(',') if r.strip()],
    )
