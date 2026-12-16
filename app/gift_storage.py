"""Storage boundary for approved plans. No payment, activation or worker.

Call only after independent approval. The runtime PostgreSQL role cannot write
these tables. The Acorn outbox and its key remain separate recovery assets.
"""
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
from hmac import compare_digest
import json

from acorn.funding import FundingQuote

from app.gift_funding import FundingLeg, GiftFunding, funding_reference
from app.gift_provisioning import asset_key, parse_plan
from app.wallets import normalize_relay
from app.migrations import timed_gifts


@dataclass(frozen=True)
class Approval:
    funding: GiftFunding
    generation: int
    return_days: int
    approved_at: int


def _open(store, scope, ciphertext):
    data = json.loads(store.cipher.decrypt(ciphertext))
    if data['owner'] != scope:
        raise ValueError('Gift record scope mismatch')
    return data['material']


def _draft(provisioner, db, account, ident):
    store = provisioner.store
    if not store.explicit_bindings or not store.database.has_gift_storage:
        raise ValueError('Gift storage unavailable')
    row = db.execute("""SELECT p.*,w.wallet_id AS origin_wallet FROM bearer_provisions p
        JOIN wallets w ON w.owner=p.funder WHERE p.id=? AND p.funder=?""",
        (ident, account)).fetchone()
    if not row or row['initialized_at'] is None:
        raise ValueError('Initialized gift required')
    saved = _open(store, row['owner'], row['encrypted_plan'])
    assets = parse_plan(json.dumps(saved[2]))
    verified = provisioner._lookup(db, account, row['request_key'], assets)
    if not verified or verified['id'] != ident:
        raise ValueError('Gift identity mismatch')
    return row, assets


def _terms(item, leg):
    q = leg.quote
    return (leg.operation, asset_key(item), q.input_keyset, q.recipient_amount, q.total_fee, q.max_fee)


def card_fingerprint(raw):
    if not isinstance(raw, bytes) or len(raw) != 100 or not raw.startswith(b'OGG1'):
        raise ValueError('Gift card mismatch')
    return sha256(raw).hexdigest()


def require_card(db, ident, origin, generation, raw):
    """Compare a trusted reader result. Callers must independently establish freshness."""
    fingerprint = card_fingerprint(raw)
    card = db.execute("""SELECT fingerprint FROM gift_nfc.issuance
        WHERE provision=? AND generation=? AND origin_wallet=? AND verified_at IS NOT NULL""",
        (ident, generation, origin)).fetchone()
    if not card or not compare_digest(card[0], fingerprint):
        raise ValueError('Gift card mismatch')


def save_approval(provisioner, account, approval, *, card=None, writer=None):
    """Insert once. Conflicts roll back the whole batch, never overwrite an earlier decision."""
    store = provisioner.store
    plan = approval.funding
    ident = plan.provision_id
    if writer is not None:
        from app.gift_reservations import ApprovalWriter
        if not isinstance(writer, ApprovalWriter) or writer.store is not store:
            raise ValueError('Invalid approval role')
    with closing((writer or store).connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        draft, assets = _draft(provisioner, db, account, ident)
        if store.database.revision == timed_gifts.REVISION:
            require_card(db, ident, draft['origin_wallet'], approval.generation, card)
        if type(approval.return_days) is not int or approval.return_days not in timed_gifts.TERMS:
            raise ValueError('Choose a fixed gift term')
        if (approval.approved_at < draft['initialized_at'] or len(plan.legs) != len(assets)
                or plan.source == plan.destination):
            raise ValueError('Invalid approval')
        service = provisioner.wallets
        for owner, expected in ((account, plan.source), (draft['owner'], plan.destination)):
            row = db.execute('SELECT encrypted FROM wallets WHERE owner=?', (owner,)).fetchone()
            material = _open(store, owner, row['encrypted'])
            identity = service.backend.public_identity(material)
            relay = service.relay(material['relay'])
            if (identity['hex'] != expected or identity['npub'] != material['npub']
                    or (owner != account and normalize_relay(plan.relay) != relay)):
                raise ValueError('Gift wallet changed')
        header = dict(version=2, policy='return_remaining', origin=draft['origin_wallet'], generation=approval.generation,
                      return_days=approval.return_days, approved_at=approval.approved_at,
                      source=plan.source, destination=plan.destination, relay=plan.relay,
                      operations=[leg.operation for leg in plan.legs])
        db.execute("""INSERT INTO gift_lifecycle
            (provision,origin_wallet,encrypted_approval,generation,return_days,approved_at)
            VALUES(?,?,?,?,?,?)""", (ident, draft['origin_wallet'], store.seal('approval:' + ident, header),
                                     approval.generation, approval.return_days, approval.approved_at))
        for item, leg in zip(assets, plan.legs, strict=True):
            q = leg.quote
            asset = asset_key(item)
            mint = service.backend.mint if item['asset'] == 'cash' else item['mint']
            if (leg.operation != funding_reference(ident, asset)
                    or (q.mint, q.unit, q.recipient_amount) != (mint, item.get('unit', 'sat'), item['amount'])
                    or q.recipient_amount > provisioner.limits.get(asset, 0) or q.residual < 0):
                raise ValueError('Changed funding intent')
            db.execute("""INSERT INTO gift_transfers
                (operation_id,asset,input_keyset,net,fee,fee_limit,provision,purpose,state,encrypted_intent)
                VALUES(?,?,?,?,?,?,?,'fund','approved',?)""",
                (*_terms(item, leg), ident, store.seal('fund:' + leg.operation, asdict(q))))


def load_approval(provisioner, account, ident):
    """Read original terms only. Never infer permission to send from this snapshot."""
    store = provisioner.store
    with closing(store.connect()) as db:
        return read_approval(provisioner, db, account, ident)


def read_approval(provisioner, db, account, ident):
    """Validate the sealed snapshot inside the caller's transaction."""
    store = provisioner.store
    draft, assets = _draft(provisioner, db, account, ident)
    row = db.execute('SELECT * FROM gift_lifecycle WHERE provision=?', (ident,)).fetchone()
    if not row:
        raise ValueError('No gift approval')
    header = _open(store, 'approval:' + ident, row['encrypted_approval'])
    legacy = header['version'] == 1 and store.database.revision != timed_gifts.REVISION
    timed = (header['version'] == 2 and header.get('policy') == 'return_remaining'
             and row['return_days'] in timed_gifts.TERMS)
    if (not (legacy or timed) or header['origin'] != row['origin_wallet']
            or header['origin'] != draft['origin_wallet']
            or any(header[k] != row[k] for k in ('generation', 'return_days', 'approved_at'))):
        raise ValueError('Inconsistent gift approval')
    rows = {r['operation_id']: r for r in db.execute(
        "SELECT * FROM gift_transfers WHERE provision=? AND purpose='fund'", (ident,))}
    if len(rows) != len(assets) or set(rows) != set(header['operations']):
        raise ValueError('Incomplete gift batch')
    legs = []
    for item, ref in zip(assets, header['operations'], strict=True):
        record = rows[ref]
        quote = FundingQuote(**_open(store, 'fund:' + ref, record['encrypted_intent']))
        leg = FundingLeg(ref, quote)
        if (ref != funding_reference(ident, asset_key(item)) or quote.recipient_amount != item['amount']
                or _terms(item, leg) != tuple(record[k] for k in
                    ('operation_id', 'asset', 'input_keyset', 'net', 'fee', 'fee_limit'))):
            raise ValueError('Inconsistent funding leg')
        legs.append(leg)
    plan = GiftFunding(ident, header['source'], header['destination'], header['relay'], tuple(legs))
    return Approval(plan, header['generation'], header['return_days'], header['approved_at'])
