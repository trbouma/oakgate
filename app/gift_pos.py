"""Gift authorization for the original same-home POS receipt. No new invoice or alternate transfer."""
import asyncio
from contextlib import closing
from hashlib import sha256
import os
import time

import bolt11

from app import gift_decisions as decisions
from app.clear_balances import payment_assets
from app.card_federation import claim_attempt, save_attempt
from app.gift_reservations import CheckoutWriter
from app.gift_settlement import _now
from app.gift_storage import _open, card_fingerprint, read_approval, require_card
from app.pos_receiving import TerminalRequests, read_receipt
from app.pos_store import POSStore
from pos.config import pos_enabled


def _check(ok):
    if not ok:
        raise ValueError('Gift payment unavailable')


def _cap(cash):
    cap = int(os.environ['OAKGATE_GIFT_POS_' + ('CASH' if cash else 'CLEAR') + '_FEE_CAP'])
    _check(0 <= cap < 2**53)
    return cap


def enabled(state):
    if (os.getenv('OAKGATE_GIFT_POS', '').lower() != 'true' or not pos_enabled() or not state.gift_provisioning
            or not state.payments or not state.payments.config.enabled):
        return False
    try:
        with closing(CheckoutWriter(state.wallets.store, os.environ['OAKGATE_GIFT_POS_URL'])):
            _cap(True)
            _cap(False)
        return True
    except Exception:
        return False


def _terminal(db, actor):
    _check(db.execute("""SELECT 1 FROM pos_terminals t JOIN wallets w ON t.owner=w.owner
        WHERE t.id=? AND t.owner=? AND t.wallet_id=? AND t.revoked IS NULL AND t.activated IS NOT NULL
        AND w.wallet_id=t.wallet_id AND w.status='active'""",
        (actor['id'], actor['owner'], actor['wallet_id'])).fetchone())


def balance_snapshot(state, actor, raw, *, limit=True):
    """Read only the gift ledger. Never use donor balances or start settlement."""
    service = state.gift_provisioning
    if limit:
        with closing(service.store.connect()) as db, db:
            _terminal(db, actor)
            POSStore._limit(db, 'card-balance:' + actor['id'], 60, 3600)
    with closing(CheckoutWriter(service.store, os.environ['OAKGATE_GIFT_POS_URL'])) as writer, \
            closing(writer.connect()) as db, db:
        _terminal(db, actor)
        card = db.execute("""SELECT i.provision,l.activated_at,
            l.deadline,l.disposition,l.revoked_at,l.retired_at FROM gift_nfc.issuance i
            JOIN bearer_provisions p ON p.id=i.provision
            LEFT JOIN gift_lifecycle l ON l.provision=i.provision
            WHERE i.fingerprint=? AND i.verified_at IS NOT NULL AND p.initialized_at IS NOT NULL""",
            (card_fingerprint(raw),)).fetchone()
        _check(card)
        deadline = card['deadline']
        if card['disposition'] == 'exhausted':
            return 'exhausted', deadline, {}
        _check(not card['disposition'] and not card['revoked_at'] and not card['retired_at'])
        if card['activated_at'] is None:
            return 'inactive', None, {}
        row, gift = decisions._load(service, db, card['provision'])
        require_card(db, card['provision'], row['origin_wallet'], row['generation'], raw)
        if gift.reservation:
            return 'pending', deadline, {}
        if not gift.balances:
            return 'exhausted', deadline, {}
        if gift.due(_now(db)):
            return 'expired', deadline, {}
        return 'active', deadline, gift.balances


async def card_balance(state, actor, raw):
    from app.pos_api import invoke
    snapshot = await invoke(balance_snapshot, state, actor, raw)
    status, deadline, balances = snapshot
    result = dict(gift_status=status, deadline=deadline)
    if status != 'active':
        return result
    clear = [dict(mint=mint, unit=unit, amount=amount)
             for (mint, unit), amount in balances.items() if unit != 'sat']
    if clear:
        # Resolve public unit labels outside the transaction. Check the same
        # card, terminal and spendable snapshot again before disclosure.
        rows = payment_assets(await state.wallets.clear_labels.resolve(clear))
        clear = [{k: row[k] for k in ('display_name', 'display_unit', 'mint', 'unit')}
                 | {'amount': str(row['amount'])} for row in rows]
        _check(await invoke(balance_snapshot, state, actor, raw, limit=False) == snapshot)
    sats = sum(amount for (_, unit), amount in balances.items() if unit == 'sat')
    return dict(result, sats=sats, clear=clear)


class _InsufficientBalance(Exception):
    """A verified balance decline before any payment attempt or reservation."""

    def __init__(self, *, empty):
        super().__init__('Insufficient balance')
        self.empty = empty


def _inspect(service, writer, actor, raw, asset, amount):
    with closing(writer.connect()) as db, db:
        _terminal(db, actor)
        card = db.execute("""SELECT i.provision,p.owner FROM gift_nfc.issuance i
            JOIN bearer_provisions p ON p.id=i.provision
            WHERE i.fingerprint=? AND i.verified_at IS NOT NULL""", (card_fingerprint(raw),)).fetchone()
        _check(card)
        ident = card[0]
        row, gift = decisions._load(service, db, ident)
        require_card(db, ident, row['origin_wallet'], row['generation'], raw)
        # Missing issuer/unit and insufficient funds are definitive only for
        # a current card with no outstanding payment. Never disclose balances.
        _check(gift.disposition is None and gift.reservation is None and _now(db) < gift.deadline)
        available = gift.balances.get(asset, 0)
        if available < amount:
            raise _InsufficientBalance(empty=available == 0)
        approved = read_approval(service, db, row['funder'], ident).funding
        remaining = available - amount
    record = service.store.get(card[1])
    _check(record and record['status'] == 'pending')
    material = record['material']
    service.wallets.relay(material['relay'])
    payer = service.wallets.backend.gift_payer(material)
    _check(payer.pubkey_hex == approved.destination and payer.public_identity()['npub'] == material['npub'])
    return ident, material, payer, remaining


def _validate(state, actor, item, payment):
    _check(payment['amount'] == item['amount'] and payment['expires'] > time.time())
    if item['purpose'] == 'cash-request':
        _check(payment['route'] == 'lightning' and item['payment_id'] == item['id'])
        invoice = state.payments.store.get(item['payment_id'])
        _check(invoice and invoice['owner'] == actor['owner'] and invoice['invoice'] == item['code']
               and invoice['amount'] == item['amount'])
        return bolt11.decode(payment['invoice']).payment_hash
    _check(payment['route'] == 'clear-request' and state.ecash.clear_available)
    review = payment['review']
    merchant = state.wallets.store.get(actor['owner'])
    _check(merchant and merchant['status'] == 'active')
    material = merchant['material']
    _check(sha256(material['npub'].encode()).hexdigest() == actor['wallet_id']
           and review['recipient_pubkey'] == state.wallets.backend.public_identity(material)['hex']
           and review['single_use'] and item['request_id'] and review['payment_request_id'] == item['request_id']
           and review['mint'] == item['mint'] and review['unit'] == item['unit'] != 'sat'
           and review['proof_amount'] == item['amount'] + review['receiver_input_fee'])
    return item['request_id']


def _evidence(payment, result, reference):
    fee = result['fee']
    _check(type(fee) is int and fee >= 0)
    if payment['route'] == 'lightning':
        _check(result['payment_hash'] == reference)
        return reference, fee
    review = payment['review']
    _check(result['payment_request_id'] == reference and result['event_id']
           and all(result[k] == review[k] for k in ('mint', 'unit', 'recipient_pubkey',
                   'requested_amount', 'proof_amount', 'receiver_input_fee')))
    return result['event_id'], fee + review['receiver_input_fee']


async def _confirm(service, writer, actor, item, attempt):
    """An uncertain send can only be checked, never resubmitted."""
    if attempt['state'] == 'submitted':
        return 'submitted'
    if 'evidence' not in attempt:
        return 'review'
    event, fee = attempt['evidence']
    _check(item['id'] == attempt['binding']['receipt']
           and sha256(item['code'].encode()).hexdigest() == attempt['binding']['code'])
    if item['purpose'] == 'clear-request':
        # Publication alone is not a Clear credit. Match the exact accepted
        # event and merchant history, not another payment of this QR.
        record = service.store.get(actor['owner'])
        _check(record and record['status'] == 'active')
        material = record['material']
        _check(sha256(material['npub'].encode()).hexdigest() == attempt['binding']['merchant'])
        receiver = service.wallets.backend.wallet(material)
        receipts = await receiver.get_clear_receipts()
        if not any(r.get('event_id') == event and r.get('status') == 'accepted'
                   and r.get('payment_request_id') == item['request_id']
                   and r.get('sender_pubkey') == attempt['sender'] for r in receipts):
            return 'processing'
        history = await receiver.get_clear_transaction_history()
        _check(any(r.get('source_event') == event and r.get('direction') == 'in'
                   and r.get('operation') == 'accept' and r.get('mint') == item['mint']
                   and r.get('unit') == item['unit'] and r.get('amount') == item['amount'] for r in history))
    with closing(writer.connect()) as db, db:
        ref, ident = attempt['id'], attempt['provision']
        row = db.execute('SELECT outcome,encrypted_intent FROM gift_reservations WHERE payment_id=? AND provision=?',
                         (ref, ident)).fetchone()
        _check(row)
        intent = _open(service.store, decisions._scope(ident, ref), row[1])
        _check(intent['checkout'] == attempt['binding'])
        if row[0] is None:
            decisions.resolve(service, db, ident, ref, 'paid', actual_fee=fee, event_id=event)
        else:
            _check(row[0] == 'paid' and intent['event_id'] == event and intent['fee'] == fee)
    save_attempt(service.store, actor['owner'], attempt, 'submitted')
    return 'submitted'


async def _pay(request, actor, row, item, raw, writer):
    state = request.app.state
    service = state.gift_provisioning
    store = service.store
    cash = item['purpose'] == 'cash-request'
    _check(cash or item['purpose'] == 'clear-request')
    asset = (state.wallets.backend.mint, 'sat') if cash else (item['mint'], item['unit'])
    # Same one-shot namespace as local and federated personal card payments.
    ref = sha256(('pos-card-debit:' + row['id']).encode()).hexdigest()[:32]
    binding = dict(receipt=row['id'], merchant=actor['wallet_id'], terminal=actor['id'],
                   credential=card_fingerprint(raw), code=sha256(item['code'].encode()).hexdigest())
    tickets = TerminalRequests(store).tickets
    try:
        previous = tickets.get(actor['owner'], ref)
    except ValueError:
        previous = None
    if previous:
        _check(previous.get('binding') == binding)
        return await _confirm(service, writer, actor, item, previous)

    try:
        ident, material, payer, remaining = _inspect(service, writer, actor, raw, asset, item['amount'])
    except _InsufficientBalance as decline:
        if not cash and decline.empty:
            return 'no-credits'
        return 'insufficient-balance'
    payment = await state.send.review_code(material, item['code'])
    reference = _validate(state, actor, item, payment)
    limit = min(remaining, _cap(cash))
    _check(payment.get('receiver_input_fee', 0) <= limit)
    _check((await read_receipt(request, actor, row, False))['state'] == 'pending')
    attempt, fresh = claim_attempt(store, actor['owner'], ref, binding,
        dict(purpose='gift-pos-debit', provision=ident, sender=payer.pubkey_hex))
    _check(fresh)
    with closing(writer.connect()) as db, db:
        _terminal(db, actor)
        decisions.reserve(service, db, ident, raw, ref, asset, item['amount'], fee_limit=limit, checkout=binding)

    def authorize():
        with closing(writer.connect()) as db, db:
            _terminal(db, actor)
            _check(payment['expires'] > time.time())
            _check(db.execute('SELECT 1 FROM gift_reservations WHERE payment_id=? AND provision=? AND outcome IS NULL',
                              (ref, ident)).fetchone())

    payer.budget = (*asset, item['amount'], limit, authorize)
    try:
        result = await state.wallets.backend.send_gift_payment(payer, payment)
        _check(payer.dispatched)
        attempt['evidence'] = _evidence(payment, result, reference)
        save_attempt(store, actor['owner'], attempt, 'processing')
    except BaseException:
        # Once the swap boundary was crossed, even a timeout can mean paid.
        if not payer.dispatched:
            with closing(writer.connect()) as db, db:
                decisions.resolve(service, db, ident, ref, 'failed', actual_fee=0)
        save_attempt(store, actor['owner'], attempt, 'review')
        raise
    if not cash:
        state.ecash.wake_owner(actor['owner'])
        # The standard POS continues polling its own receipt while the inbox settles.
        return 'submitted'
    return await _confirm(service, writer, actor, item, attempt)


async def pay(request, actor, key, raw):
    state = request.app.state
    store = state.wallets.store
    tickets = TerminalRequests(store)
    row = tickets.find(actor, key)
    _check(row)
    item = tickets.tickets.get(actor['owner'], row['id'])
    with closing(store.connect()) as db, db:
        POSStore._limit(db, 'gift-pos:' + actor['id'], 30, 60)
    try:
        with closing(CheckoutWriter(store, os.environ['OAKGATE_GIFT_POS_URL'])) as writer:
            async with asyncio.timeout(55):
                return {'state': await _pay(request, actor, row, item, raw, writer)}
    except Exception:
        return {'state': 'review'}


async def reconcile_pending(state):
    """Only match existing sender evidence. Never initiate a payment or consume a card."""
    service = state.gift_provisioning
    store = service.store
    with closing(store.connect()) as db:
        pending = list(db.execute("""SELECT w.owner,w.id FROM gift_reservations r
            JOIN wallet_requests w ON w.id=r.payment_id
            WHERE r.outcome IS NULL AND w.state='processing' ORDER BY r.reserved_at"""))
    if not pending:
        return
    tickets = TerminalRequests(store).tickets
    with closing(CheckoutWriter(store, os.environ['OAKGATE_GIFT_POS_URL'])) as writer:
        for owner, ident in ((r[0], r[1]) for r in pending):
            try:
                attempt = tickets.get(owner, ident)
                if attempt.get('purpose') != 'gift-pos-debit' or 'evidence' not in attempt:
                    continue
                item = tickets.get(owner, attempt['binding']['receipt'])
                async with asyncio.timeout(20):
                    await _confirm(service, writer, {'owner': owner}, item, attempt)
            except Exception:
                # Missing or inconsistent evidence keeps the original reservation.
                continue


async def reconcile_loop(state):
    while True:
        try:
            await reconcile_pending(state)
        except Exception:
            # Do not log credentials or Acorn data.
            import logging
            logging.getLogger(__name__).warning('Gift payment reconciliation unavailable')
        await asyncio.sleep(10)
