import asyncio

import pytest

from app.payment_diagnostics import payment_failure_reason


@pytest.mark.parametrize(('error', 'reason'), [
    (RuntimeError('error writing proofs: rate-limited: verification capacity reached SECRET'), 'relay_verification_capacity'),
    (RuntimeError('rate-limited: SECRET'), 'relay_rate_limited'),
    (RuntimeError('Proof publish could not be verified on: SECRET'), 'proof_publication_unconfirmed'),
    (RuntimeError('error writing proofs: SECRET'), 'proof_write_failed'),
    (RuntimeError('wallet contains stale proofs. SECRET'), 'stale_proofs_reported'),
    (RuntimeError('Transfer outcome unresolved SECRET'), 'transfer_outcome_unresolved'),
    (TimeoutError('SECRET'), 'timeout'),
    (asyncio.CancelledError('SECRET'), 'cancelled'),
    (RuntimeError('cashuA_SECRET nsec_SECRET invoice_SECRET'), 'unclassified'),
])
def test_only_static_reason_codes_are_returned(error, reason):
    assert payment_failure_reason(error) == reason


def test_wrapped_and_cyclic_exceptions_are_bounded():
    outer = RuntimeError('SECRET')
    inner = RuntimeError('rate-limited: verification capacity reached')
    outer.__cause__ = inner
    inner.__cause__ = outer
    assert payment_failure_reason(outer) == 'relay_verification_capacity'


def test_suppressed_context_is_not_classified():
    error = RuntimeError('SECRET')
    error.__context__ = TimeoutError('SECRET')
    error.__suppress_context__ = True
    assert payment_failure_reason(error) == 'unclassified'
