"""Offline policy model for designs 059 and 062. No custody or payment operations."""
from dataclasses import dataclass, field


@dataclass
class Gift:
    origin: str
    deadline: int | None
    accepted: bool = False
    reservation: str | None = None
    disposition: tuple[str, str] | None = None
    retired: bool = False
    _pending: set[tuple[str, ...]] = field(default_factory=set)

    def due(self, now):
        return not self.accepted and self.deadline is not None and now >= self.deadline

    def available(self, now):
        return self.disposition is None and self.reservation is None and not self.due(now)

    def reserve(self, now, payment):
        if not payment or not self.available(now):
            return False
        self.reservation = payment
        return True

    def resolve(self, payment, outcome):
        if not payment or payment != self.reservation or outcome not in ('paid', 'failed'):
            return False
        self.accepted |= outcome == 'paid'
        self.reservation = None
        return True

    def decide(self, now, assets, *, claimant=None):
        """One serialized decision after authorization. No claimant means the expiry worker."""
        if self.disposition is not None or self.reservation is not None:
            return False
        if claimant is None:
            if not self.due(now):
                return False
            decision = ('return', self.origin)
        else:
            if not claimant or self.due(now):
                return False
            decision = ('redeem', claimant)
        self._pending = set(assets)
        self.disposition = decision
        self.accepted |= claimant is not None
        return True

    def delivered(self, asset, destination):
        """Model independently confirmed receipt, never a submission acknowledgment."""
        if not self.disposition or destination != self.disposition[1] or asset not in self._pending:
            return False
        self._pending.remove(asset)
        return True

    def retire(self, *, empty, settled):
        if self.retired or not self.disposition or self._pending or not empty or not settled:
            return False
        self.retired = True
        return True
