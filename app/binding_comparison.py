"""Phase 3 observation only. Never return a candidate owner to a caller."""
import asyncio
from collections import Counter
from contextlib import closing
import logging

from app.custody import identity_key, resolve_wallet_owner

logger = logging.getLogger('uvicorn.error.oakgate.bindings')
NORMAL = ('active', 'pending', 'unconnected')
OUTCOMES = NORMAL + ('missing', 'mismatch', 'orphan', 'error')


def compare_binding(store, user):
    # One snapshot so concurrent wallet setup cannot look like a partial write.
    legacy = resolve_wallet_owner(user)
    with closing(store.connect()) as db:
        row = db.execute("""SELECT
            (SELECT status FROM wallets WHERE owner=?) AS legacy_status,
            (SELECT owner FROM wallet_bindings WHERE account_key=?) AS bound_owner""",
            (legacy, identity_key(user))).fetchone()
    status, bound = row['legacy_status'], row['bound_owner']
    if bound is None:
        return 'unconnected' if status is None else 'missing'
    if bound != legacy:
        return 'mismatch'
    if status is None:
        return 'orphan'
    return status if status in ('active', 'pending') else 'error'


class BindingComparison:
    """Per application worker. Only the event loop updates the counters."""

    def __init__(self):
        self.counts = Counter()

    async def observe(self, store, user):
        if not getattr(getattr(store, 'database', None), 'has_bindings', False):
            return
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(compare_binding, store, user), timeout=1)
        except Exception:
            # Diagnostics cannot authorize, deny, or disclose exception details.
            result = 'error'
        self.counts[result] += 1
        total = sum(self.counts.values())
        if result not in NORMAL or self.counts[result] == 1 or total % 100 == 0:
            log = logger.info if result in NORMAL else logger.warning
            log('wallet_binding_comparison %s', ' '.join(
                f'{name}={self.counts[name]}' for name in OUTCOMES))
