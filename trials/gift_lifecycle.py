"""Offline policy model for designs 059 and 062. No custody or payment operations."""
from dataclasses import dataclass, field

Asset = tuple[str, ...]


def _valid_amounts(amount, fee):
    return type(amount) is int and amount > 0 and type(fee) is int and fee >= 0


@dataclass
class Gift:
    """An activated gift with a separate balance for every mint and unit."""
    origin: str
    deadline: int | None
    balances: dict[Asset, int]
    accepted: bool = field(default=False, init=False)
    reservation: tuple[str, Asset, int] | None = field(default=None, init=False)
    disposition: tuple[str, str | None] | None = field(default=None, init=False)
    retired: bool = field(default=False, init=False)
    _payments: set[str] = field(default_factory=set, init=False)

    def __post_init__(self):
        if not self.balances or not all(_valid_amounts(n, 0) for n in self.balances.values()):
            raise ValueError('Activation requires positive funded balances')
        self.balances = dict(self.balances)

    def due(self, now):
        return (self.disposition is None and not self.accepted
                and self.deadline is not None and now >= self.deadline)

    def available(self, now):
        return (bool(self.balances) and self.disposition is None
                and self.reservation is None and not self.due(now))

    def reserve(self, now, payment, asset, amount, *, fee=0):
        """Reserve a positive purchase. Neither the reservation nor a fee commits value."""
        if (not payment or payment in self._payments or not self.available(now)
                or not _valid_amounts(amount, fee) or amount + fee > self.balances.get(asset, 0)):
            return False
        self.reservation = (payment, asset, amount + fee)
        self._payments.add(payment)
        return True

    def resolve(self, payment, outcome, *, empty=False, settled=False):
        """Only a confirmed payment commits the gift. Unknown outcomes stay reserved."""
        if not self.reservation or payment != self.reservation[0] or outcome not in ('paid', 'failed'):
            return False
        _, asset, debit = self.reservation
        self.reservation = None
        if outcome == 'paid':
            self.accepted = True
            self.balances[asset] -= debit
            if not self.balances[asset]:
                del self.balances[asset]
            if not self.balances:
                self.retire(empty=empty, settled=settled)
        return True

    def decide(self, now, *, claimant=None):
        """Lock all remaining assets to one destination. No financial receipt yet."""
        if not self.balances or self.disposition is not None or self.reservation is not None:
            return False
        if claimant is None:
            if not self.due(now):
                return False
            self.disposition = ('return', self.origin)
        else:
            if not claimant or self.due(now):
                return False
            self.disposition = ('redeem', claimant)
        return True

    def delivered(self, asset, destination, amount, *, fee=0):
        """Confirm an independently verified net delivery and its approved fees."""
        if (not self.disposition or destination != self.disposition[1]
                or not _valid_amounts(amount, fee) or amount + fee != self.balances.get(asset)):
            return False
        del self.balances[asset]
        if self.disposition[0] == 'redeem':
            self.accepted = True
        return True

    def retire(self, *, empty, settled):
        """Check both expected balances and independent inventory/settlement evidence."""
        if (self.retired or self.reservation or self.balances
                or empty is not True or settled is not True):
            return False
        if self.disposition is None:
            if not self.accepted:
                return False
            self.disposition = ('exhausted', None)
        self.retired = True
        return True
