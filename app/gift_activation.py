"""Explicit wallet review, card re-read and exact-net funding on revision 0006."""
import asyncio
import base64
from contextlib import closing, contextmanager
from dataclasses import asdict
import json
import os
import re
import secrets

from acorn.funding import FundingQuote
from acorn.outbox import TransferJournal
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.clear_balances import balance_rows, payment_assets
from app.gift_decisions import activate
from app.gift_funding import FundingLeg, GiftFunding, quote_prepared
from app.gift_provisioning import asset_key, require
from app.gift_reservations import ApprovalWriter, FundingWriter
from app.gift_settlement import _now, advance_funding
from app.gift_storage import Approval, _draft, _open, read_approval, require_card, save_approval
from app.migrations import timed_gifts
from app.sessions import record_key

REVIEW_TTL = 120


def _cap(asset):
    cap = int(os.environ['OAKGATE_GIFT_' + asset.upper() + '_FEE_CAP'])
    require(0 <= cap < 2**63)
    return cap


@contextmanager
def _resources(store):
    journal = TransferJournal(os.environ['OAKGATE_GIFT_JOURNAL'], os.environ['OAKGATE_GIFT_JOURNAL_KEY'])
    with closing(ApprovalWriter(store, os.environ['OAKGATE_GIFT_APPROVAL_URL'])) as approvals, \
            closing(FundingWriter(store, os.environ['OAKGATE_GIFT_WORKER_URL'])) as worker:
        yield approvals, worker, journal


def enabled(service):
    if (os.getenv('OAKGATE_GIFT_FUNDING', '').lower() != 'true'
            or service.store.database.revision != timed_gifts.REVISION):
        return False
    try:
        with _resources(service.store):
            for key in service.limits:
                _cap(key.split(':')[0])
        return True
    except Exception:
        # A missing journal or incorrect role must never disable ordinary wallet access.
        return False


def _inspect(service, account, ident, generation, days):
    with closing(service.store.connect()) as db:
        draft, assets = _draft(service, db, account, ident)
        card = db.execute("""SELECT fingerprint FROM gift_nfc.issuance WHERE provision=?
            AND generation=? AND origin_wallet=? AND verified_at IS NOT NULL""",
            (ident, generation, draft['origin_wallet'])).fetchone()
        require(card, 409)
        caps = {asset_key(a): _cap(a['asset']) for a in assets}
        prior = None
        states = {}
        row = db.execute('SELECT activated_at,disposition FROM gift_lifecycle WHERE provision=?',
                         (ident,)).fetchone()
        if row:
            require(row[0] is None and row[1] is None, 409)
            prior = read_approval(service, db, account, ident)
            require((generation, days) == (prior.generation, prior.return_days), 409)
            states = dict((r[0], r[1]) for r in db.execute(
                "SELECT operation_id,state FROM gift_transfers WHERE provision=? AND purpose='fund'", (ident,)))
        return card[0], caps, prior, states, _now(db)


async def _review(service, sessions, scope, account, ident, generation, days):
    fingerprint, caps, prior, states, now = await run_in_threadpool(
        _inspect, service, account, ident, generation, days)
    plan = prior.funding if prior else await quote_prepared(service, account, ident, caps)
    lines = []
    for leg in plan.legs:
        q = leg.quote
        lines.append(dict(mint=q.mint, unit=q.unit, amount=str(q.recipient_amount),
                          fee=str(q.total_fee), debit=str(q.debit), state=states.get(leg.operation, 'approved')))
    token = secrets.token_urlsafe(32)
    key = record_key('gift-review', scope + token)
    sealed = service.store.seal(key, [now, asdict(plan), prior.approved_at if prior else None])
    await sessions.put(key, sealed.decode(), REVIEW_TTL)
    return dict(token=token, generation=generation, days=days, lines=lines,
                payload=base64.b64encode(bytes.fromhex(fingerprint)).decode())


async def _check_received(service, owner, assets, destination):
    """Reopen the pending Acorn independently before starting the deadline."""
    record = await run_in_threadpool(service.store.get, owner)
    require(record and record['status'] == 'pending', 409)
    material = record['material']
    backend = service.wallets.backend
    require(backend.public_identity(material)['hex'] == destination, 409)
    expected = {asset_key(a): a['amount'] for a in assets}
    received = {}
    if 'cash:sat' in expected:
        received['cash:sat'] = await service.wallets.balance(material)
    if any(a['asset'] == 'clear' for a in assets):
        rows = await asyncio.wait_for(backend.clear_balances(material), 40)
        for row in payment_assets(balance_rows(rows)):
            received['clear:' + row['id']] = row['amount']
    require(received == expected, 409)


async def _fund(service, sessions, scope, account, ident, generation, days, form):
    key = record_key('gift-review', scope + form['token'])
    sealed = await sessions.pop(key)
    require(sealed, 409)
    stamp, data, original = _open(service.store, key, sealed.encode())
    raw = base64.b64decode(form['payload'], validate=True)
    data['legs'] = tuple(FundingLeg(item['operation'], FundingQuote(**item['quote'])) for item in data['legs'])
    plan = GiftFunding(**data)
    _, caps, prior, states, now = _inspect(service, account, ident, generation, days)
    require(0 <= now - stamp <= REVIEW_TTL and plan.provision_id == ident, 409)
    approval = Approval(plan, generation, days, original if original is not None else now)
    require(prior is None if original is None else prior == approval, 409)
    with closing(service.store.connect()) as db:
        draft, assets = _draft(service, db, account, ident)
        require_card(db, ident, draft['origin_wallet'], generation, raw)
        for asset, leg in zip(assets, plan.legs, strict=True):
            if states.get(leg.operation, 'approved') == 'approved':
                require(leg.quote.total_fee <= caps[asset_key(asset)], 409)
    with _resources(service.store) as (approvals, worker, journal):
        if not prior:
            save_approval(service, account, approval, card=raw, writer=approvals)
        for _ in plan.legs:
            if await advance_funding(service, account, approval, verified_generation=generation,
                                     journal=journal, writer=worker, recover_only=False, reviewed_at=now):
                break
        else:
            raise ValueError('Funding incomplete')
        await _check_received(service, draft['owner'], assets, plan.destination)
        with closing(approvals.connect()) as db, db:
            deadline = activate(service, db, ident, raw)
    return dict(state='active', deadline=deadline)


async def command(service, sessions, account, session_id, action, form):
    fields = {'csrf', 'gift', 'generation', 'purpose', 'days'}
    if action == 'fund':
        fields.update(('token', 'payload'))
    require(set(form) == fields and len(form.multi_items()) == len(fields))
    ident = form['gift']
    require(form['purpose'] == 'fund' and re.fullmatch('[0-9a-f]{32}', ident)
            and re.fullmatch('[1-9][0-9]{0,17}', form['generation'])
            and form['days'] in {str(t) for t in timed_gifts.TERMS})
    scope = json.dumps([session_id, account, ident, form['generation'], form['days']])
    args = service, sessions, scope, account, ident, int(form['generation']), int(form['days'])
    try:
        if action == 'review':
            return await _review(*args)
        return await _fund(*args, form)
    except Exception:
        raise HTTPException(409, 'Gift unavailable. Reload to check its status.') from None
