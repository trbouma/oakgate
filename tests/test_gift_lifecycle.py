"""Synthetic decision traces, not concurrency or settlement integration tests."""
import pytest

from trials.gift_lifecycle import Gift

CASH = ('cash', 'sat')
RED = ('clear', 'red.invalid', 'credit')
BLUE = ('clear', 'blue.invalid', 'credit')
MIXED = (CASH, RED, BLUE)


def test_deadline_applies_even_without_worker():
    gift = Gift('alice', 30)
    assert gift.available(29) and not gift.accepted
    assert not gift.decide(29, MIXED)
    assert not gift.reserve(30, 'late')
    assert not gift.decide(30, MIXED, claimant='bob')
    assert gift.decide(35, MIXED)
    assert gift.disposition == ('return', 'alice')
    assert not gift.decide(36, MIXED)


def test_no_expiry_and_empty_redemption():
    gift = Gift('alice', None)
    assert not gift.decide(999, ())
    assert gift.decide(999, (), claimant='bob')
    assert gift.retire(empty=True, settled=True)


@pytest.mark.parametrize('outcome', ['paid', 'failed'])
def test_pending_purchase_across_deadline(outcome):
    gift = Gift('alice', 30)
    assert gift.reserve(29, 'first')
    assert not gift.decide(29, MIXED, claimant='bob')
    assert not gift.resolve('first', 'unknown')
    assert not gift.resolve('other', 'paid')
    assert not gift.decide(31, MIXED)
    assert gift.resolve('first', outcome)
    assert not gift.resolve('first', 'failed')
    if outcome == 'paid':
        assert gift.available(32)
        assert gift.reserve(32, 'next')
        assert gift.resolve('next', 'failed')
        assert not gift.decide(33, MIXED)
        assert gift.decide(34, MIXED, claimant='bob')
    else:
        assert gift.decide(32, MIXED)
        assert not gift.decide(33, MIXED, claimant='bob')


@pytest.mark.parametrize('winner,other', [('bob', 'carol'), ('carol', 'bob')])
def test_single_claim_and_no_return_after_commit(winner, other):
    gift = Gift('alice', 30)
    assert gift.decide(29, MIXED, claimant=winner)
    assert not gift.decide(29, MIXED, claimant=other)
    assert not gift.reserve(29, 'purchase')
    assert not gift.decide(30, MIXED)
    assert gift.disposition == ('redeem', winner)


@pytest.mark.parametrize('claimant', [None, 'bob'])
def test_retirement_needs_every_asset_and_final_checks(claimant):
    gift = Gift('alice', 30)
    assert gift.decide(30 if claimant is None else 29, MIXED, claimant=claimant)
    destination = claimant or 'alice'
    assert not gift.delivered(CASH, 'other')
    assert gift.delivered(CASH, destination)
    assert not gift.delivered(CASH, destination)
    assert gift.delivered(RED, destination)
    assert not gift.retire(empty=True, settled=True)
    assert not gift.available(31)
    assert gift.delivered(BLUE, destination)
    assert not gift.retire(empty=False, settled=True)
    assert not gift.retire(empty=True, settled=False)
    assert gift.retire(empty=True, settled=True)
    assert not gift.retire(empty=True, settled=True)
    assert not gift.available(35)
