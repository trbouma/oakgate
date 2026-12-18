"""Internal 0006 transactions. No HTTP authority, worker grants or external I/O.

The caller owns the PostgresConnection write transaction, authenticates
the terminal/claimant and verifies independent payment/inventory evidence.
Never authorize a payment from these expected balances alone.
"""
from app.gift_lifecycle import Gift
from app.gift_settlement import _evidence, _now
from app.gift_storage import _open, card_fingerprint, read_approval, require_card
from app.migrations import timed_gifts


def _require(ok):
    if not ok:
        raise ValueError('Gift unavailable or requires reconciliation')


def _locked(db, ident, *, decided=False):
    _require(db.writing and db.execute('SELECT version_num FROM alembic_version').fetchone()[0]
             == timed_gifts.REVISION)
    row = db.execute("""SELECT g.*,p.funder FROM gift_lifecycle g
        JOIN bearer_provisions p ON p.id=g.provision
        WHERE g.provision=? FOR UPDATE OF g""", (ident,)).fetchone()
    _require(row and bool(row['disposition']) == decided and row['retired_at'] is None)
    return row


def _funded(service, db, row):
    ident = row['provision']
    approval = read_approval(service, db, row['funder'], ident)
    plan = approval.funding
    balances = {}
    events = set()
    for leg in plan.legs:
        transfer = db.execute("""SELECT event_id,encrypted_evidence FROM gift_transfers
            WHERE operation_id=? AND provision=? AND purpose='fund' AND state='confirmed'""",
            (leg.operation, ident)).fetchone()
        _require(transfer and transfer[0] not in events)
        events.add(transfer[0])
        proof = _open(service.store, 'confirmed:' + leg.operation, transfer[1])
        _require(proof == _evidence(plan, leg, dict(state='confirmed', event_id=transfer[0])))
        key = (leg.quote.mint, leg.quote.unit)
        _require(key not in balances)
        balances[key] = leg.quote.recipient_amount
    return balances


def activate(service, db, ident, raw):
    """Only after approved funding. Revalidate the exact issued generation."""
    row = _locked(db, ident)
    _require(row['activated_at'] is None)
    require_card(db, ident, row['origin_wallet'], row['generation'], raw)
    _require(_funded(service, db, row))
    now = _now(db)
    deadline = now + row['return_days'] * 86400
    db.execute('UPDATE gift_lifecycle SET activated_at=?,deadline=? WHERE provision=?',
               (now, deadline, ident))
    return deadline


def credit_scope(ident, payment):
    return 'gift-credit:' + ident + ':' + payment


def _scope(ident, payment):
    return 'gift-debit:' + ident + ':' + payment


def _load(service, db, ident):
    row = _locked(db, ident)
    _require(row['activated_at'] is not None)
    gift = Gift(row['origin_wallet'], row['deadline'], _funded(service, db, row))
    # Database timestamps have second precision. Two purchases in one second
    # must replay in the original order even if an earlier fee cap was higher.
    history = []
    credits = set()
    for r in db.execute("""SELECT * FROM gift_reservations WHERE provision=?""", (ident,)):
        payment = r['payment_id']
        incoming = payment.startswith('credit:')
        scope = credit_scope(ident, payment) if incoming else _scope(ident, payment)
        intent = _open(service.store, scope, r['encrypted_intent'])
        history.append((r, intent))
    for seq, (r, intent) in enumerate(sorted(history, key=lambda pair: pair[1]['sequence'])):
        payment = r['payment_id']
        _require(intent['sequence'] == seq and intent['reserved_at'] == r['reserved_at'])
        _require(intent['outcome'] == r['outcome'] and r['reserved_at'] >= row['activated_at'])
        if payment.startswith('credit:'):
            from app.gift_credit import verify_intent
            verify_intent(row, payment, intent, credits)
            _require(gift.reserve_credit(r['reserved_at'], payment, tuple(intent['asset']), intent['amount']))
            if r['outcome']:
                _require(gift.resolve_credit(payment, r['outcome']))
            continue
        _require(gift.reserve(r['reserved_at'], payment, tuple(intent['asset']),
                              intent['amount'], fee=intent['cap']))
        if r['outcome']:
            _require(gift.resolve(payment, r['outcome'], actual_fee=intent['fee']))
    _require(gift.accepted == (row['accepted_at'] is not None))
    return row, gift


def reserve_card(service, db, raw, payment, asset, amount, *, fee_limit):
    """Resolve only a verified gift. The payer ID must never come from the terminal."""
    row = db.execute("""SELECT provision FROM gift_nfc.issuance
        WHERE fingerprint=? AND verified_at IS NOT NULL""", (card_fingerprint(raw),)).fetchone()
    _require(row)
    ident = row[0]
    reserve(service, db, ident, raw, payment, asset, amount, fee_limit=fee_limit)
    return ident


def reserve(service, db, ident, raw, payment, asset, amount, *, fee_limit, checkout=None):
    row, gift = _load(service, db, ident)
    require_card(db, ident, row['origin_wallet'], row['generation'], raw)
    now = _now(db)
    _require(gift.reserve(now, payment, asset, amount, fee=fee_limit))
    intent = dict(asset=asset, amount=amount, cap=fee_limit, outcome=None,
                  sequence=gift.payment_count - 1, reserved_at=now)
    if checkout is not None:
        intent['checkout'] = checkout
    db.execute("""INSERT INTO gift_reservations(payment_id,provision,reserved_at,encrypted_intent)
        VALUES(?,?,?,?)""", (payment, ident, now, service.store.seal(_scope(ident, payment), intent)))


def resolve(service, db, ident, payment, outcome, *, actual_fee, event_id=None):
    """Use only a definitive payment result. Unknown outcomes keep the hold."""
    _, gift = _load(service, db, ident)
    _require(gift.reservation and type(actual_fee) is int and (outcome == 'paid' or actual_fee == 0))
    _, asset, amount, cap = gift.reservation
    _require(gift.resolve(payment, outcome, actual_fee=actual_fee))
    now = _now(db)
    previous = db.execute('SELECT reserved_at,encrypted_intent FROM gift_reservations WHERE payment_id=?',
                          (payment,)).fetchone()
    reserved_at = previous[0]
    intent = dict(asset=asset, amount=amount, cap=cap, outcome=outcome, fee=actual_fee,
                  sequence=gift.payment_count - 1, reserved_at=reserved_at)
    original = _open(service.store, _scope(ident, payment), previous[1])
    if 'checkout' in original:
        intent['checkout'] = original['checkout']
        if outcome == 'paid':
            _require(isinstance(event_id, str) and event_id)
            intent['event_id'] = event_id
    _require(db.execute("""UPDATE gift_reservations SET outcome=?,resolved_at=?,encrypted_intent=?
        WHERE payment_id=? AND provision=? AND resolved_at IS NULL""",
        (outcome, now, service.store.seal(_scope(ident, payment), intent), payment, ident)).rowcount == 1)
    if outcome == 'paid':
        db.execute('UPDATE gift_lifecycle SET accepted_at=COALESCE(accepted_at,?) WHERE provision=?',
                   (now, ident))
    return gift.balances


def decide(service, db, ident, *, claimant=None, raw=None):
    """Lock the destination and record what is owed. No transfer submission."""
    row, gift = _load(service, db, ident)
    if claimant is not None:
        require_card(db, ident, row['origin_wallet'], row['generation'], raw)
        _require(db.execute("""SELECT 1 FROM wallets w JOIN wallet_bindings b ON w.owner=b.owner
            WHERE w.wallet_id=? AND w.status='active'""", (claimant,)).fetchone())
    now = _now(db)
    _require(gift.decide(now, claimant=claimant))
    batch = dict(purpose=gift.disposition[0], destination=gift.disposition[1],
                 amounts=[[list(asset), gross] for asset, gross in sorted(gift.balances.items())],
                 receipts=[])
    db.execute("""UPDATE gift_lifecycle SET disposition=?,destination_wallet=?,revoked_at=?,
        encrypted_disposition=? WHERE provision=?""", (*gift.disposition, now,
        service.store.seal('settlement:' + ident, batch), ident))
    return gift.disposition, gift.balances


def exhaust(service, db, ident, *, empty, settled):
    _, gift = _load(service, db, ident)
    _require(gift.retire(empty=empty, settled=settled))
    now = _now(db)
    closure = service.store.seal('exhausted:' + ident, dict(retired_at=now))
    db.execute("""UPDATE gift_lifecycle SET disposition='exhausted',revoked_at=?,retired_at=?,
        encrypted_closure=?,encrypted_disposition=? WHERE provision=?""",
        (now, now, closure, service.store.seal('settlement:' + ident, dict(purpose='exhausted')), ident))


def _settlement(service, db, ident):
    row = _locked(db, ident, decided=True)
    batch = _open(service.store, 'settlement:' + ident, row['encrypted_disposition'])
    _require(batch['purpose'] == row['disposition'] and batch['destination'] == row['destination_wallet'])
    gift = Gift(row['origin_wallet'], row['deadline'], {tuple(k): v for k, v in batch['amounts']})
    gift.disposition = (batch['purpose'], batch['destination'])
    for receipt in batch['receipts']:
        _require(gift.delivered(tuple(receipt['asset']), receipt['destination'],
                                receipt['net'], fee=receipt['fee']))
    return gift, batch


def outstanding(service, db, ident):
    """Recover a locked obligation without inferring delivery from wallet balances."""
    gift, _ = _settlement(service, db, ident)
    return gift.disposition, gift.balances


def record_delivery(service, db, ident, destination, asset, *, net, fee, reference):
    """After independent receipt verification for all keysets of this asset."""
    gift, batch = _settlement(service, db, ident)
    _require(reference and all(r['reference'] != reference for r in batch['receipts']))
    _require(gift.delivered(asset, destination, net, fee=fee))
    batch['receipts'].append(dict(asset=asset, net=net, fee=fee,
                                  destination=destination, reference=reference))
    db.execute("""UPDATE gift_lifecycle SET encrypted_disposition=?,
        accepted_at=COALESCE(accepted_at,?) WHERE provision=?""",
        (service.store.seal('settlement:' + ident, batch),
         _now(db) if batch['purpose'] == 'redeem' else None, ident))


def retire(service, db, ident, *, empty, settled):
    gift, batch = _settlement(service, db, ident)
    _require(gift.retire(empty=empty, settled=settled))
    now = _now(db)
    closure = service.store.seal('closed:' + ident, dict(retired_at=now, settlement=batch))
    db.execute('UPDATE gift_lifecycle SET retired_at=?,encrypted_closure=? WHERE provision=?',
               (now, closure, ident))
