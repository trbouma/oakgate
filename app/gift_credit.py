"""Same-home wallet payments to active gifts. One review, one journal operation.

Credit reservations share the gift's unique open slot and movement sequence.
The sender is also held across crashes, including when new credits are disabled.
"""
import base64
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
import re
import secrets

from acorn.funding import FundingQuote
from acorn.outbox import TransferJournal

from app import gift_decisions as decisions
from app.auth import cookie_name
from app.gift_activation import REVIEW_TTL, _cap
from app.gift_funding import GiftFunding, FundingLeg, funding_reference
from app.gift_provisioning import asset_key
from app.gift_reservations import CheckoutWriter, credit_pending, credit_prefix
from app.gift_settlement import _available, _evidence, _now
from app.gift_storage import _open, card_fingerprint, read_approval
from app.sessions import record_key


class ReviewDeclined(ValueError):
    """Only fixed, locally generated explanations are safe for the Send page."""


def check(condition):
    if not condition:
        raise ValueError('Gift payment unavailable')


def enabled(state):
    return (os.getenv('OAKGATE_GIFT_RECEIVE', '').lower() == 'true'
            and state.gift_funding_enabled and state.gift_pos_enabled)


def _writer(service):
    return CheckoutWriter(service.store, os.environ['OAKGATE_GIFT_POS_URL'])


def _journal():
    return TransferJournal(os.environ['OAKGATE_GIFT_JOURNAL'], os.environ['OAKGATE_GIFT_JOURNAL_KEY'])


def _plan(data):
    leg, = data['legs']
    return GiftFunding(**{**data, 'legs': (FundingLeg(leg['operation'], FundingQuote(**leg['quote'])),)})


def verify_intent(row, payment, intent, credits):
    plan = _plan(intent['plan'])
    leg, = plan.legs
    q = leg.quote
    check(payment == credit_prefix(intent['sender']) + leg.operation
          and leg.operation == funding_reference(plan.provision_id, asset_key(intent['item']))
          and intent['generation'] == row['generation'] and intent['deadline'] == row['deadline']
          and tuple(intent['asset']) == (q.mint, q.unit) and intent['amount'] == q.recipient_amount)
    check(intent['outcome'] != 'paid' or intent['dispatched'])
    if intent['outcome'] == 'paid':
        event = intent['evidence']['event']
        check(event and event not in credits and intent['evidence'] ==
              _evidence(plan, leg, dict(state='confirmed', event_id=event)))
        credits.add(event)


def _wallet(service, owner, status):
    record = service.store.get(owner)
    check(record and record['status'] == status)
    material = record['material']
    service.wallets.relay(material['relay'])
    wallet = service.wallets.backend.wallet(material)
    check(wallet.public_identity()['npub'] == material['npub'])
    return wallet


def is_gift(payload):
    try:
        raw = base64.b64decode(payload, validate=True)
    except ValueError:
        return False
    return len(raw) == 100 and raw.startswith(b'OGG1')


def _inspect(service, db, account, fingerprint, item):
    match = db.execute("""SELECT i.provision,p.owner,i.generation,i.origin_wallet FROM gift_nfc.issuance i
        JOIN bearer_provisions p ON p.id=i.provision
        WHERE i.fingerprint=? AND i.verified_at IS NOT NULL""", (fingerprint,)).fetchone()
    if not match:
        raise ReviewDeclined('This gift card is not verified on this OakGate server.')
    ident, owner = match[0], match[1]
    row, gift = decisions._load(service, db, ident)
    check(match[2] == row['generation'] and match[3] == row['origin_wallet'])
    now = _now(db)
    if now >= gift.deadline:
        raise ReviewDeclined('This gift has expired.')
    if gift.reservation:
        raise ReviewDeclined('Another payment on this gift is still pending. Wait for it to settle.')
    check(gift.available(now) and not row['revoked_at'])
    asset = (item.get('mint', service.wallets.backend.mint), item.get('unit', 'sat'))
    limit = service.limits.get(asset_key(item), 0)
    if not limit:
        raise ReviewDeclined('This balance is not enabled for gifts. Choose a different balance.')
    if gift.balances.get(asset, 0) + item['amount'] > limit:
        unit = 'sats' if item['asset'] == 'cash' else 'credits'
        raise ReviewDeclined(f'This payment would take the gift over its limit of {limit} {unit}. '
                             'Check the card balance and try a smaller amount.')
    sender = _wallet(service, account, 'active')
    recipient = _wallet(service, owner, 'pending')
    check(recipient.pubkey_hex == read_approval(service, db, row['funder'], ident).funding.destination)
    return dict(ident=ident, owner=owner, generation=row['generation'], deadline=row['deadline'],
                asset=list(asset), sequence=gift.payment_count), sender, recipient, now


def _key(request, account, token):
    sid = request.cookies[cookie_name(request, 'session')]
    return record_key('gift-credit', json.dumps([sid, account, token]))


async def review(request, account, form):
    state = request.app.state
    check(enabled(state) and form.get('payment_method', 'auto') == 'auto'
          and not form.get('address') and not form.get('comment'))
    service = state.gift_provisioning
    raw = base64.b64decode(form['card_payload'], validate=True)
    check(re.fullmatch('[1-9][0-9]{0,17}', form['amount']))
    item = dict(asset='cash', amount=int(form['amount']))
    name = 'Cash'
    if form.get('asset'):
        asset, = (a for a in await state.send.clear_assets(account) if a['id'] == form['asset'])
        check(asset['unit'] != 'sat')
        item.update(asset='clear', mint=asset['mint'], unit=asset['unit'])
        name = asset['display_name']
    with closing(_writer(service)) as writer, closing(writer.connect()) as db, db:
        info, sender, recipient, now = _inspect(service, db, account, card_fingerprint(raw), item)
    # Each contribution needs a new journal ID, independent of initial funding.
    plan = await GiftFunding.plan(dict(id=secrets.token_hex(16), state='initialized', assets=[item]),
        sender, recipient, cash_mint=service.wallets.backend.mint,
        fee_limits={asset_key(item): _cap(item['asset'])})
    q = plan.legs[0].quote
    check((q.mint, q.unit) == tuple(info['asset']))
    token = secrets.token_urlsafe(32)
    key = _key(request, account, token)
    review = dict(**info, sender=account, stamp=now, item=item, plan=asdict(plan),
                  amount=item['amount'], fingerprint=card_fingerprint(raw))
    await state.store.put(key, service.store.seal(key, review).decode(), REVIEW_TTL)
    return dict(token=token, name=name, unit=q.unit, mint=q.mint, amount=q.recipient_amount,
                fee=q.total_fee, debit=q.debit,
                deadline=datetime.fromtimestamp(info['deadline'], timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'))


def _reserve(service, writer, journal, account, intent):
    fingerprint = intent.pop('fingerprint')
    item = intent['item']
    plan = _plan(intent['plan'])
    leg, = plan.legs
    payment = credit_prefix(account) + leg.operation
    with closing(writer.connect()) as db, db:
        info, sender, recipient, now = _inspect(service, db, account, fingerprint, item)
        check(all(intent[k] == value for k, value in info.items()) and intent['sender'] == account
              and 0 <= now - intent['stamp'] <= REVIEW_TTL and leg.quote.total_fee <= _cap(item['asset'])
              and plan.progress(journal, sender, leg) is None)
        plan._check(sender, recipient, leg)
        with closing(service.store.connect()) as reader:
            _available(reader, account, leg.operation, True)
            check(not credit_pending(reader, account))
        intent.update(outcome=None, reserved_at=now, dispatched=False)
        scope = decisions.credit_scope(info['ident'], payment)
        db.execute("""INSERT INTO gift_reservations(payment_id,provision,reserved_at,encrypted_intent)
            VALUES(?,?,?,?)""", (payment, info['ident'], now, service.store.seal(scope, intent)))
        decisions._load(service, db, info['ident'])
    return payment, sender, recipient


def _update(service, writer, payment, *, dispatch=False, progress=None):
    with closing(writer.connect()) as db, db:
        row = db.execute("""SELECT provision,encrypted_intent FROM gift_reservations
            WHERE payment_id=? AND outcome IS NULL""", (payment,)).fetchone()
        check(row)
        ident = row[0]
        scope = decisions.credit_scope(ident, payment)
        intent = _open(service.store, scope, row[1])
        _, gift = decisions._load(service, db, ident)
        check(gift.reservation and gift.reservation[0] == payment)
        now = _now(db)
        if dispatch:
            check(not intent['dispatched'] and now < intent['deadline']
                  and 0 <= now - intent['stamp'] <= REVIEW_TTL)
            intent['dispatched'] = True
        elif progress is None:
            check(not intent['dispatched'])
            intent['outcome'] = 'failed'
        else:
            check(intent['dispatched'])
            plan = _plan(intent['plan'])
            intent.update(outcome='paid', evidence=_evidence(plan, plan.legs[0], progress))
        check(db.execute("""UPDATE gift_reservations SET outcome=?,resolved_at=?,encrypted_intent=?
            WHERE payment_id=? AND outcome IS NULL""", (intent['outcome'], None if dispatch else now,
            service.store.seal(scope, intent), payment)).rowcount == 1)
        decisions._load(service, db, ident)


async def confirm(request, account, form):
    state = request.app.state
    check(enabled(state) and form.get('terms') == 'accepted' and set(form) == {'token', 'csrf', 'terms'}
          and len(form.multi_items()) == 3)
    service = state.gift_provisioning
    key = _key(request, account, form['token'])
    sealed = await state.store.pop(key)
    check(sealed)
    intent = _open(service.store, key, sealed.encode())
    plan = _plan(intent['plan'])
    leg, = plan.legs
    with closing(_writer(service)) as writer:
        journal = _journal()
        payment, sender, recipient = _reserve(service, writer, journal, account, intent)
        def authorize(ref):
            check(ref == leg.operation and enabled(state))
            _update(service, writer, payment, dispatch=True)
            return True
        try:
            await plan.submit(journal, sender, recipient, leg, before_reserve=authorize)
            progress = await plan.recover(journal, sender, recipient, leg)
            _update(service, writer, payment, progress=progress)
            return 'paid'
        except Exception:
            if plan.progress(journal, sender, leg) is None:
                _update(service, writer, payment)
                return 'failed'
            return 'pending'


async def reconcile(service, payment):
    """Offline operator recovery with app writers stopped. Never submit a new debit."""
    with closing(_writer(service)) as writer:
        with closing(writer.connect()) as db, db:
            row = db.execute("""SELECT provision,encrypted_intent FROM gift_reservations
                WHERE payment_id=? AND outcome IS NULL""", (payment,)).fetchone()
            check(row and payment.startswith('credit:'))
            decisions._load(service, db, row[0])
            intent = _open(service.store, decisions.credit_scope(row[0], payment), row[1])
        if not intent['dispatched']:
            _update(service, writer, payment)
            return
        sender = _wallet(service, intent['sender'], 'active')
        recipient = _wallet(service, intent['owner'], 'pending')
        plan = _plan(intent['plan'])
        progress = await plan.recover(_journal(), sender, recipient, plan.legs[0])
        _update(service, writer, payment, progress=progress)
