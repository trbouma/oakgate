"""Internal gift settlement primitives. No routes or background workers.

The caller must supply the trusted initialized provision and Acorns opened
by AcornBackend, serialize spending and preserve the original approved plan.
The optional Android funding flow and isolated trials use these methods.
"""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from acorn.funding import FundingQuote
from acorn.sweep_restore import require_restore
from starlette.concurrency import run_in_threadpool

from app.gift_provisioning import asset_key, parse_plan
from app.wallets import normalize_relay


def funding_reference(ident, key):
    return sha256(f'gift-funding-v1:{ident}:{key}'.encode()).hexdigest()


def _read_provision(provisioner, account, ident):
    """Resolve only an initialized pending gift owned by this funding request."""
    store = provisioner.store
    if not store.explicit_bindings or not store.database.has_provisioning:
        raise ValueError('Gift provisioning unavailable')
    with closing(store.connect()) as db:
        draft = db.execute(
            'SELECT request_key,encrypted_plan FROM bearer_provisions WHERE id=? AND funder=?',
            (ident, account)).fetchone()
        if draft is None:
            raise ValueError('Gift unavailable')
        saved = json.loads(store.cipher.decrypt(draft['encrypted_plan']))
        assets = parse_plan(json.dumps(saved['material'][2]))
        # Reuse preparation's binding, bearer marker and sealed-plan checks.
        row = provisioner._lookup(db, account, draft['request_key'], assets)
        if row is None or row['id'] != ident or row['initialized_at'] is None:
            raise ValueError('Gift unavailable')
        if any(item['amount'] > provisioner.limits.get(asset_key(item), 0) for item in assets):
            raise ValueError('Gift exceeds current limits')
        owner = row['owner']
    giver, gift = store.get(account), store.get(owner)
    if not giver or not gift or giver['status'] != 'active' or gift['status'] != 'pending':
        raise ValueError('Gift unavailable')
    return assets, giver['material'], gift['material']


async def quote_prepared(provisioner, account, ident, fee_limits):
    """Internal read-only preview. The authenticated account must come from the server."""
    assets, source, destination = await run_in_threadpool(_read_provision, provisioner, account, ident)
    service = provisioner.wallets
    for material in (source, destination):
        service.relay(material['relay'])
    backend = service.backend
    giver, gift = backend.wallet(source), backend.wallet(destination)
    if (giver.public_identity()['npub'] != source['npub']
            or gift.public_identity()['npub'] != destination['npub']):
        raise ValueError('Custody identity mismatch')
    return await GiftFunding.plan(dict(id=ident, state='initialized', assets=assets),
                                  giver, gift, cash_mint=backend.mint, fee_limits=fee_limits)


@dataclass(frozen=True)
class FundingLeg:
    operation: str
    quote: FundingQuote


@dataclass(frozen=True)
class GiftFunding:
    provision_id: str
    source: str
    destination: str
    relay: str
    legs: tuple[FundingLeg, ...]

    @classmethod
    async def plan(cls, provision, giver, gift, *, cash_mint, fee_limits):
        """Quote the entire initialized plan. Each fee cap is in its own asset."""
        ident = provision['id']
        if (provision['state'] != 'initialized' or not re.fullmatch('[0-9a-f]{32}', ident)
                or giver.pubkey_hex == gift.pubkey_hex):
            raise ValueError('Invalid gift provision')
        relay = normalize_relay(gift.home_relay)
        assets = parse_plan(json.dumps(provision['assets']))
        if (set(fee_limits) != {asset_key(item) for item in assets}
                or any(type(limit) is not int or limit < 0 for limit in fee_limits.values())):
            raise ValueError('Require an explicit fee limit for each gift asset')
        legs = []
        for item in assets:
            key = asset_key(item)
            cap = fee_limits[key]
            amount = item['amount']
            if item['asset'] == 'cash':
                mint, unit = cash_mint, 'sat'
                await giver._load_proofs()
                quote = await giver.quote_cash_funding(mint, amount, max_fee=cap)
            else:
                mint, unit = item['mint'], item['unit']
                quote = await giver.quote_clear_funding(mint, unit, amount, max_fee=cap)
            if ((quote.mint, quote.unit, quote.recipient_amount) != (mint, unit, amount)
                    or quote.max_fee != cap or not 0 <= quote.total_fee <= cap
                    or quote.debit != amount + quote.total_fee or quote.residual < 0):
                raise ValueError('Gift quote differs from requested terms')
            # Discover missing restore support before the first debit of a mixed gift.
            # Acorn repeats this check at submission.
            await require_restore(giver, quote)
            # A new amount, keyset or destination must never create another debit ID.
            ref = funding_reference(ident, key)
            legs.append(FundingLeg(ref, quote))
        return cls(ident, giver.pubkey_hex, gift.pubkey_hex, relay, tuple(legs))

    def _check(self, giver, gift, leg):
        if (giver.pubkey_hex != self.source or gift.pubkey_hex != self.destination
                or normalize_relay(gift.home_relay) != self.relay or leg not in self.legs):
            raise ValueError('Gift funding terms changed')

    def progress(self, journal, giver, leg):
        if giver.pubkey_hex != self.source or leg not in self.legs:
            raise ValueError('Gift funding terms changed')
        return journal.checked_status(giver, leg.operation, leg.quote,
                                      recipient=self.destination, relay=self.relay)

    async def submit(self, journal, giver, gift, leg, *, before_reserve=None):
        self._check(giver, gift, leg)
        if leg.quote.unit == 'sat':
            # Submission uses a freshly opened Acorn. Restore validation needs
            # the mint mapping from its proofs before Acorn can reserve inputs.
            await giver._load_proofs()
        return await giver.send_recoverable_funding(
            journal, leg.operation, leg.quote, recipient=self.destination, relay=self.relay,
            before_reserve=before_reserve)

    async def recover(self, journal, giver, gift, leg):
        self._check(giver, gift, leg)
        return await settle(journal, giver, gift, leg.operation, leg.quote, self.relay)

    def confirmed(self, journal, giver, gift):
        events = set()
        for leg in self.legs:
            self._check(giver, gift, leg)
            result = self.progress(journal, giver, leg)
            if (not result or result['state'] != 'confirmed' or not result['event_id']
                    or result['recipient_amount'] != leg.quote.recipient_amount):
                return False
            events.add(result['event_id'])
        return bool(events) and len(events) == len(self.legs)


async def settle(journal, sender, receiver, ref, leg, relay):
    """Resume only the original operation and target its exact event."""
    progress = journal.checked_status(sender, ref, leg, recipient=receiver.pubkey_hex, relay=relay)
    if progress is None:
        raise ValueError('Missing transfer journal entry')
    if progress['state'] in ('prepared', 'submitted'):
        progress = await sender.reconcile_sweep(journal, ref, receiver)
    if progress['state'] in ('swapping', 'exported', 'prepared'):
        progress = await sender.resume_sweep(journal, ref)
    if progress['state'] == 'submitted':
        event = progress['event_id']
        if not event:
            raise RuntimeError('Missing transfer event')
        query = dict(event_id=event, since=0, advance_cursor=False, relays=[relay])
        if leg.unit == 'sat':
            await receiver.sweep_ecash_transfers(**query, finalize=True)
        else:
            await receiver.sweep_clear_transfers(**query)
            rows = [row for row in await receiver.get_clear_receipts() if row['event_id'] == event]
            if len(rows) != 1:
                raise RuntimeError('Missing or ambiguous Clear receipt')
            row = rows[0]
            if (row['sender_pubkey'] != sender.pubkey_hex or row['mint'] != leg.mint
                    or row['unit'] != leg.unit or row['amount'] != leg.recipient_amount
                    or row['keyset_ids'] != [leg.output_keyset]):
                raise RuntimeError('Clear receipt does not match intent')
            if row['status'] == 'pending':
                await receiver.accept_pending_clear_receipt(event)
        progress = await sender.reconcile_sweep(journal, ref, receiver)
    if progress['state'] != 'confirmed':
        raise RuntimeError('Unresolved transfer')
    return progress
