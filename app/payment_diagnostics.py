"""Allowlisted diagnostic hints, never raw wallet/provider exception messages."""
import asyncio


def payment_failure_reason(error):
    """Classify a bounded exception chain; this does not establish fund movement."""
    messages = []
    seen = set()
    timed_out = cancelled = False
    for _ in range(8):
        if error is None or id(error) in seen:
            break
        seen.add(id(error))
        timed_out |= isinstance(error, TimeoutError)
        cancelled |= isinstance(error, asyncio.CancelledError)
        try:
            messages.append(str(error)[:8192].lower())
        except Exception:
            pass
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    text = '\n'.join(messages)
    # Only these static labels leave this function, not messages, URLs or tokens.
    if 'rate-limited: verification capacity reached' in text:
        return 'relay_verification_capacity'
    if 'rate-limited:' in text:
        return 'relay_rate_limited'
    if 'proof publish could not be verified' in text:
        return 'proof_publication_unconfirmed'
    if 'error writing proofs' in text:
        return 'proof_write_failed'
    if 'stale proofs' in text:
        return 'stale_proofs_reported'
    if 'outcome unresolved' in text:
        return 'transfer_outcome_unresolved'
    if cancelled:
        return 'cancelled'
    if timed_out:
        return 'timeout'
    return 'unclassified'
