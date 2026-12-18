"""Policy for time-limited gifts (059 and 062). No custody or payment operations."""
from dataclasses import dataclass, field

Asset = tuple[str, ...]


def _valid_amounts(amount, fee):
    return type(amount) is int and amount > 0 and type(fee) is int and fee >= 0


@dataclass
class Gift:
    """An activated gift with a separate balance for every mint and unit."""
    origin: str
    deadline: int
    balances: dict[Asset, int]
    accepted: bool = field(default=False, init=False)
    reservation: tuple[str, Asset, int, int | None] | None = field(default=None, init=False)
    disposition: tuple[str, str | None] | None = field(default=None, init=False)
    retired: bool = field(default=False, init=False)
    _payments: set[str] = field(default_factory=set, init=False)

    def __post_init__(self):
        if not self.origin or type(self.deadline) is not int or self.deadline <= 0:
            raise ValueError('Activation requires a donor and a fixed deadline')
        if not self.balances or not all(_valid_amounts(n, 0) for n in self.balances.values()):
            raise ValueError('Activation requires positive funded balances')
        self.balances = dict(self.balances)

    @property
    def payment_count(self):
        return len(self._payments)

    def due(self, now):
        return bool(self.balances) and self.disposition is None and now >= self.deadline

    def available(self, now):
        return (bool(self.balances) and self.disposition is None
                and self.reservation is None and not self.due(now))

    def reserve(self, now, payment, asset, amount, *, fee=0):
        """Reserve a positive purchase. Neither the reservation nor a fee commits value."""
        if (not payment or payment in self._payments or not self.available(now)
                or not _valid_amounts(amount, fee) or amount + fee > self.balances.get(asset, 0)):
            return False
        self.reservation = (payment, asset, amount, fee)
        self._payments.add(payment)
        return True

    def reserve_credit(self, now, payment, asset, amount):
        """An incoming transfer excludes purchases, redemption and expiry."""
        if (not payment or payment in self._payments or not self.available(now)
                or not _valid_amounts(amount, 0)):
            return False
        self.reservation = (payment, asset, amount, None)
        self._payments.add(payment)
        return True

    def resolve_credit(self, payment, outcome):
        if (not self.reservation or self.reservation[0] != payment
                or self.reservation[3] is not None or outcome not in ('paid', 'failed')):
            return False
        _, asset, amount, _ = self.reservation
        if outcome == 'paid':
            self.balances[asset] = self.balances.get(asset, 0) + amount
        self.reservation = None
        return True

    def resolve(self, payment, outcome, *, actual_fee=None, empty=False, settled=False):
        """Only a confirmed payment commits the gift. Unknown outcomes stay reserved."""
        if not self.reservation or payment != self.reservation[0] or outcome not in ('paid', 'failed'):
            return False
        _, asset, amount, cap = self.reservation
        if cap is None:
            return False
        if actual_fee is None and cap and outcome == 'paid':
            return False
        fee = 0 if actual_fee is None else actual_fee
        if outcome == 'failed' and fee != 0:
            return False
        if not _valid_amounts(amount, fee) or fee > cap:
            return False
        self.reservation = None
        if outcome == 'paid':
            self.accepted = True
            self.balances[asset] -= amount + fee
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
