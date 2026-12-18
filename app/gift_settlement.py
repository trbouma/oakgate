"""Internal funding and recovery for reviewed wallet requests and operator reconciliation.

Each fresh debit requires independent authorization and a verified generation.
An expired worker lease allows reconciliation, never a replacement debit.
"""
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import secrets
import time

from app.custody import Busy
from app.gift_provisioning import asset_key
from app.gift_reservations import connection, credit_pending, reserved
from app.gift_storage import _draft, _open, read_approval


REVIEW_SECONDS = 300
WORKER_SECONDS = 90


def _evidence(plan, leg, progress):
    if not progress or progress['state'] != 'confirmed' or not progress['event_id']:
        raise ValueError('Missing Acorn confirmation')
    return dict(operation=leg.operation, event=progress['event_id'], source=plan.source,
                destination=plan.destination, quote=asdict(leg.quote))


def _validate(service, db, account, approval, generation, *, initiating=False):
    store = service.store
    plan = approval.funding
    ident = plan.provision_id
    if (type(generation) is not int or generation != approval.generation
            or read_approval(service, db, account, ident) != approval):
        raise ValueError('Gift review changed')
    draft, assets = _draft(service, db, account, ident)
    if not db.execute('''SELECT 1 FROM gift_lifecycle WHERE provision=?
                       AND activated_at IS NULL AND disposition IS NULL''', (ident,)).fetchone():
        raise ValueError('Gift already closed or activated')
    backend = service.wallets.backend
    for item, leg in zip(assets, plan.legs, strict=True):
        q = leg.quote
        if ((initiating and q.mint != item.get('mint', backend.mint)) or q.unit != item.get('unit', 'sat')
                or (item['asset'] == 'clear' and q.unit == 'sat')
                or (initiating and q.recipient_amount > service.limits.get(asset_key(item), 0))
                or min(q.change, q.residual, q.sender_fee, q.receiver_fee) < 0
                or q.total_fee > q.max_fee):
            raise ValueError('Gift terms unavailable')
    wallets = []
    for owner, expected in ((account, plan.source), (draft['owner'], plan.destination)):
        row = db.execute('SELECT * FROM wallets WHERE owner=?', (owner,)).fetchone()
        material = _open(store, owner, row['encrypted'])
        relay = service.wallets.relay(material['relay'])
        wallet = backend.wallet(material)
        if (wallet.pubkey_hex != expected or wallet.public_identity()['npub'] != material['npub']
                or sha256(material['npub'].encode()).hexdigest() != row['wallet_id']
                or (owner != account and relay != plan.relay)):
            raise ValueError('Gift wallet changed')
        wallets.append(wallet)
    return wallets


def _now(db):
    # Use one clock for worker takeover across PostgreSQL hosts.
    if hasattr(db, 'connection'):
        return db.execute('SELECT floor(extract(epoch from clock_timestamp()))::bigint').fetchone()[0]
    return int(time.time())


def _preflight(store, row):
    sealed = row['encrypted_evidence']
    return (row['state'] == 'started' and row['event_id'] is None and sealed is not None
            and _open(store, 'preflight:' + row['operation_id'], sealed) == row['lease'])


def _available(db, account, ref, fresh):
    if reserved(db, account, except_operation=ref):
        raise Busy
    if db.execute('SELECT 1 FROM wallets WHERE owner=? AND lease_until>=?',
                  (account, time.time())).fetchone():
        raise Busy
    if fresh and db.execute("""SELECT 1 FROM outgoing_payments WHERE owner=?
                            AND state IN ('sending','unknown')""", (account,)).fetchone():
        raise Busy


def _reserve(service, account, approval, generation, journal, recover_only, writer, operation, reviewed_at=None):
    plan = approval.funding
    with connection(service, writer) as db, db:
        db.execute('BEGIN IMMEDIATE')
        sender, recipient = _validate(service, db, account, approval, generation)
        now = _now(db)
        events = set()
        for leg in plan.legs:
            ref = leg.operation
            row = db.execute('SELECT * FROM gift_transfers WHERE operation_id=?', (ref,)).fetchone()
            progress = plan.progress(journal, sender, leg)
            if row['state'] == 'confirmed':
                evidence = _open(service.store, 'confirmed:' + ref, row['encrypted_evidence'])
                if (evidence != _evidence(plan, leg, progress) or row['event_id'] != evidence['event']
                        or evidence['event'] in events):
                    raise ValueError('Gift confirmation mismatch')
                events.add(evidence['event'])
                continue
            if operation is not None and ref != operation:
                raise Busy
            fresh = row['state'] == 'approved'
            if row['lease_until'] and row['lease_until'] > now:
                raise Busy
            if fresh:
                # Only the wallet's consumed review may renew the original sealed batch.
                reviewed = approval.approved_at if reviewed_at is None else reviewed_at
                if recover_only or reviewed < approval.approved_at or not 0 <= now - reviewed <= REVIEW_SECONDS:
                    raise ValueError('Fresh funding authorization required')
                _validate(service, db, account, approval, generation, initiating=True)
            if (fresh != (progress is None) or row['encrypted_evidence'] is not None
                    or (row['event_id'] and (not progress or row['event_id'] != progress['event_id']))):
                raise ValueError('Gift journal mismatch')
            _available(db, account, ref, fresh)
            # Funding role cannot read checkout rows. The shared transaction
            # lock prevents incoming transfers starting between checks.
            with closing(service.store.connect()) as reader:
                if credit_pending(reader, account):
                    raise Busy
            token = secrets.token_hex(24)
            marker = service.store.seal('preflight:' + ref, token) if fresh else None
            db.execute("""UPDATE gift_transfers SET lease=?,lease_until=?,next_attempt=NULL,
                          encrypted_evidence=?,state=CASE WHEN state='approved' THEN 'started' ELSE state END
                          WHERE operation_id=?""", (token, now + WORKER_SECONDS, marker, ref))
            return sender, recipient, leg, token, fresh
    return None


def _dispatch_guard(service, writer, operation, token):
    """Consume the current worker's preflight marker before Acorn commits inputs."""
    def authorize(ref):
        if ref != operation:
            raise Busy
        with connection(service, writer) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("""SELECT * FROM gift_transfers WHERE operation_id=?
                                AND purpose='fund' AND lease=?""", (ref, token)).fetchone()
            if not row or not _preflight(service.store, row):
                raise Busy
            if not db.execute("""UPDATE gift_transfers SET encrypted_evidence=NULL
                    WHERE operation_id=? AND state='started' AND lease=? AND lease_until>?
                    AND encrypted_evidence IS NOT NULL""", (ref, token, _now(db))).rowcount:
                raise Busy
        # OakGate committed first. If Acorn's commit fails, keep the hold for review.
        return True

    return authorize


def release_unsubmitted(service, operation, *, writer=None, token=None):
    """Release only a provably pre-dispatch attempt. Without a token require expiry."""
    with connection(service, writer) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("""SELECT * FROM gift_transfers WHERE operation_id=?
                            AND purpose='fund'""", (operation,)).fetchone()
        if not row or not _preflight(service.store, row):
            return False
        if token is None and row['lease_until'] > _now(db):
            raise Busy
        if token is not None and row['lease'] != token:
            raise Busy
        return bool(db.execute("""UPDATE gift_transfers SET state='approved',encrypted_evidence=NULL,
                lease=NULL,lease_until=NULL,next_attempt=NULL WHERE operation_id=? AND lease=?""",
                (operation, row['lease'])).rowcount)


def _record(service, account, approval, generation, writer, leg, token, progress):
    plan = approval.funding
    ref = leg.operation
    if progress is None and release_unsubmitted(service, ref, writer=writer, token=token):
        return
    with connection(service, writer) as db, db:
        db.execute('BEGIN IMMEDIATE')
        _validate(service, db, account, approval, generation)
        now = _now(db)
        evidence = None
        event = progress and progress.get('event_id')
        state = 'held'
        if progress and progress['state'] == 'confirmed':
            evidence = service.store.seal('confirmed:' + ref, _evidence(plan, leg, progress))
            state = 'confirmed'
        elif event:
            state = 'submitted'
        due = now + 60 if progress and state != 'confirmed' else None
        if not db.execute("""UPDATE gift_transfers SET state=?,event_id=COALESCE(event_id,?),
                encrypted_evidence=?,lease=NULL,lease_until=NULL,next_attempt=? WHERE operation_id=?
                AND lease=? AND lease_until>? AND (event_id IS NULL OR event_id=?)""",
                (state, event, evidence, due, ref, token, now, event)).rowcount:
            raise Busy


async def advance_funding(service, account, approval, *, verified_generation, journal,
                          recover_only=True, writer=None, operation=None, reviewed_at=None):
    """Advance at most one leg. Return True only after the whole batch verifies."""
    if type(recover_only) is not bool:
        raise ValueError('Expected explicit funding mode')
    args = service, account, approval, verified_generation
    work = _reserve(*args, journal, recover_only, writer, operation, reviewed_at)
    if not work:
        return True
    sender, recipient, leg, token, fresh = work
    plan = approval.funding
    try:
        if fresh:
            guard = _dispatch_guard(service, writer, leg.operation, token)
            await plan.submit(journal, sender, recipient, leg, before_reserve=guard)
        await plan.recover(journal, sender, recipient, leg)
    finally:
        progress = plan.progress(journal, sender, leg)
        _record(*args, writer, leg, token, progress)
    return leg == plan.legs[-1] and bool(progress) and progress['state'] == 'confirmed'


def pending_funding(service, *, limit=25):
    """List unresolved funding operations for internal review, without wallet data."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Invalid batch size')
    from contextlib import closing
    with closing(service.store.connect()) as db:
        now = _now(db)
        rows = db.execute("""SELECT operation_id,state,next_attempt,lease_until FROM gift_transfers
            WHERE purpose='fund' AND state IN ('started','held','submitted')
            AND (lease_until IS NULL OR lease_until<=?)
            AND (next_attempt IS NULL OR next_attempt<=?)
            ORDER BY COALESCE(next_attempt,lease_until,0),operation_id LIMIT ?""", (now, now, limit))
        return [dict(row) for row in rows]


async def reconcile_funding(service, operation, *, journal, writer=None):
    """Resolve one existing operation. Never authorize or move on to a new debit."""
    with connection(service, writer) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("""SELECT p.funder,p.id,t.* FROM gift_transfers t
            JOIN bearer_provisions p ON p.id=t.provision
            WHERE t.operation_id=? AND t.purpose='fund'""", (operation,)).fetchone()
        if not row or row['state'] == 'approved':
            raise ValueError('No attempted funding operation')
        account = row['funder']
        approval = read_approval(service, db, account, row['id'])
        if row['state'] == 'confirmed':
            sender, _ = _validate(service, db, account, approval, approval.generation)
            leg = next(leg for leg in approval.funding.legs if leg.operation == operation)
            evidence = _evidence(approval.funding, leg, approval.funding.progress(journal, sender, leg))
            if (row['event_id'] != evidence['event'] or
                    _open(service.store, 'confirmed:' + operation, row['encrypted_evidence']) != evidence):
                raise ValueError('Gift confirmation mismatch')
            return 'confirmed'
        if row['lease_until'] and row['lease_until'] > _now(db):
            raise Busy
        unsubmitted = _preflight(service.store, row)
    if unsubmitted:
        if not release_unsubmitted(service, operation, writer=writer):
            raise Busy
        return 'unsubmitted'
    await advance_funding(service, account, approval, verified_generation=approval.generation,
                          journal=journal, writer=writer, recover_only=True, operation=operation)
    return 'confirmed'
