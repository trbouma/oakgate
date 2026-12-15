"""Phase 5C.1. Disposable identities only. No application routes or custody store."""
from dataclasses import dataclass
from hashlib import sha256
import json
import secrets

from acorn.acorn import Acorn
from acorn.sweep import SweepLeg
from acorn.funding import FundingQuote

from app.gift_funding import GiftFunding, FundingLeg, settle
from app.gift_provisioning import asset_key
from app.wallets import AcornBackend

RELAY = 'wss://test.invalid'
CASH = ('https://sat.invalid', 'sat')
RED = ('https://red.invalid', 'cmu-00aabbccddeeff11')
BLUE = ('https://blue.invalid', RED[1])


@dataclass(frozen=True)
class Transfer:
    source: str
    destination: str
    operation: str
    leg: SweepLeg | FundingQuote


class TrialWallets(AcornBackend):
    """Use the normal adapter to open only fresh trial identities."""

    def __init__(self):
        super().__init__(mint=CASH[0])
        self.provision_id = secrets.token_hex(16)
        self.funding = None
        self.disposition = ()
        self.material = {role: dict(Acorn.generate_recovery_material(), relay=RELAY)
                         for role in ('giver', 'gift', 'holder')}

    def open(self, role):
        return self.wallet(self.material[role])

    def funding_confirmed(self, journal):
        """Check the entire original batch, even if only one leg is being resumed."""
        return self.funding is not None and self.funding.confirmed(
            journal, self.open('giver'), self.open('gift'))

    async def _fund(self, amounts, fee_limit):
        items, caps = [], {}
        for asset, amount in amounts.items():
            if asset not in (CASH, RED, BLUE):
                raise ValueError('Unknown gift asset')
            item = (dict(asset='cash', amount=amount) if asset == CASH else
                    dict(asset='clear', mint=asset[0], unit=asset[1], amount=amount))
            items.append(item)
            # Synthetic Clear mints are free. Only Cash can use the sat allowance.
            caps[asset_key(item)] = fee_limit if asset == CASH else 0
        provision = dict(id=self.provision_id, state='initialized', assets=items)
        self.funding = await GiftFunding.plan(
            provision, self.open('giver'), self.open('gift'), cash_mint=self.mint, fee_limits=caps)
        return tuple(Transfer('giver', 'gift', leg.operation, leg.quote) for leg in self.funding.legs)

    async def plan(self, purpose, amounts, fee_limit, *, journal=None):
        """Require exact net amounts for every asset before starting any leg."""
        source, destination = {'fund': ('giver', 'gift'), 'redeem': ('gift', 'holder'),
                               'return': ('gift', 'giver')}[purpose]
        if purpose == 'fund':
            if self.funding:
                raise ValueError('Funding already planned')
        elif self.disposition or journal is None or not self.funding_confirmed(journal):
            raise ValueError('Gift unavailable')
        if not amounts or type(fee_limit) is not int or fee_limit < 0:
            raise ValueError('Missing approval')
        if purpose == 'fund':
            return await self._fund(amounts, fee_limit)
        wallet = self.open(source)
        transfers = []
        for asset, amount in amounts.items():
            if asset not in (CASH, RED, BLUE) or type(amount) is not int or amount <= 0:
                raise ValueError('Invalid trial asset or amount')
            mint, unit = asset
            if asset == CASH:
                await wallet._load_proofs()
                legs = await wallet.quote_cash_sweep(mint)
            else:
                legs = await wallet.quote_clear_sweep(mint, unit)
            if (not legs or any(leg.blocked_reason or leg.residual for leg in legs)
                    or sum(leg.recipient_amount for leg in legs) != amount):
                raise ValueError('Full sweep cannot deliver the approved amount')
            for leg in legs:
                fee_limit -= leg.sender_fee + leg.receiver_fee
                if fee_limit < 0:
                    raise ValueError('Fee limit exceeded')
                # One gift per trial. Bind a stable reference to each distinct leg.
                key = json.dumps([self.provision_id, purpose, mint, unit, leg.input_keyset])
                ref = sha256(key.encode()).hexdigest()
                transfers.append(Transfer(source, destination, ref, leg))
        self.disposition = tuple(transfers)
        return self.disposition

    def check_intent(self, transfer):
        if transfer.source == 'giver' and transfer.destination == 'gift' and self.funding:
            leg = FundingLeg(transfer.operation, transfer.leg)
            if leg in self.funding.legs:
                return leg
        if transfer not in self.disposition:
            raise ValueError('Unapproved transfer')

    async def submit(self, journal, transfer):
        funding = self.check_intent(transfer)
        sender = self.open(transfer.source)
        recipient = self.open(transfer.destination)
        if funding:
            return await self.funding.submit(journal, sender, recipient, funding)
        return await sender.send_recoverable_sweep(
            journal, transfer.operation, transfer.leg, recipient=recipient.pubkey_hex, relay=RELAY)

    async def recover(self, journal, transfer):
        funding = self.check_intent(transfer)
        sender = self.open(transfer.source)
        receiver = self.open(transfer.destination)
        if funding:
            return await self.funding.recover(journal, sender, receiver, funding)
        return await settle(journal, sender, receiver, transfer.operation, transfer.leg, RELAY)
