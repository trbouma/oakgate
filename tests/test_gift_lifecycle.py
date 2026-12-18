"""Synthetic decision traces, not concurrency or settlement integration tests."""
import pytest

from app.gift_lifecycle import Gift

CASH = ('cash', 'sat')
RED = ('clear', 'red.invalid', 'credit')
BLUE = ('clear', 'blue.invalid', 'credit')
MIXED = {CASH: 5, RED: 8, BLUE: 8}


def test_deadline_applies_even_without_worker():
    gift = Gift('alice', 30, MIXED)
    assert gift.available(29) and not gift.accepted
    assert not gift.decide(29)
    assert not gift.reserve(30, 'late', CASH, 1)
    assert not gift.decide(30, claimant='bob')
    assert gift.decide(35)
    assert gift.disposition == ('return', 'alice')
    assert not gift.decide(36)


@pytest.mark.parametrize('balances', [{}, {CASH: 0}, {RED: -1}, {BLUE: True}])
def test_no_empty_or_invalid_gift(balances):
    with pytest.raises(ValueError):
        Gift('alice', 30, balances)


@pytest.mark.parametrize('asset,amount,fee', [
    (CASH, 0, 0), (RED, 0, 1), (CASH, -1, 0), (RED, True, 0),
    (BLUE, 0.5, 0), (CASH, 1, -1), (CASH, 5, 1), (('other',), 1, 0),
])
def test_no_commitment_without_positive_valid_transaction(asset, amount, fee):
    gift = Gift('alice', 30, MIXED)
    assert not gift.reserve(29, 'invalid', asset, amount, fee=fee)
    assert not gift.resolve('invalid', 'paid')
    assert not gift.retire(empty=True, settled=True)
    assert not gift.accepted and gift.balances == MIXED
    assert gift.decide(30)


@pytest.mark.parametrize('deadline', [None, 0, -1, True, 1.5])
def test_new_gifts_require_a_fixed_deadline(deadline):
    with pytest.raises(ValueError):
        Gift('alice', deadline, MIXED)


@pytest.mark.parametrize('outcome', ['paid', 'failed'])
def test_pending_purchase_across_deadline(outcome):
    gift = Gift('alice', 30, MIXED)
    assert gift.reserve(29, 'first', CASH, 1)
    assert not gift.decide(29, claimant='bob')
    assert not gift.resolve('first', 'unknown')
    assert not gift.resolve('other', 'paid')
    assert not gift.accepted
    assert not gift.retire(empty=True, settled=True)
    assert not gift.decide(31)
    assert gift.resolve('first', outcome)
    assert not gift.resolve('first', 'failed')
    assert gift.accepted == (outcome == 'paid')
    assert gift.balances[CASH] == (4 if outcome == 'paid' else 5)
    assert not gift.available(32)
    assert not gift.reserve(32, 'next', RED, 1)
    assert not gift.decide(32, claimant='bob')
    assert gift.decide(33)
    assert gift.disposition == ('return', 'alice')


@pytest.mark.parametrize('asset', MIXED)
def test_purchase_keeps_deadline_for_every_asset(asset):
    gift = Gift('alice', 30, MIXED)
    assert gift.reserve(1, 'purchase', asset, 1)
    assert gift.resolve('purchase', 'paid')
    assert gift.accepted and gift.available(29)
    assert not gift.reserve(2, 'purchase', asset, 1)
    assert gift.due(30) and not gift.available(30)
    assert not gift.decide(30, claimant='bob')
    assert gift.decide(30)
    for key, amount in MIXED.items():
        assert gift.delivered(key, 'alice', amount - int(key == asset))
    assert gift.accepted and gift.retire(empty=True, settled=True)


@pytest.mark.parametrize('claimant', [None, 'bob'])
def test_partial_cash_and_clear_with_actual_fees(claimant):
    gift = Gift('alice', 30, MIXED)
    assert gift.reserve(4, 'trip', CASH, 2, fee=2)
    assert not gift.resolve('trip', 'paid')
    assert not gift.resolve('trip', 'failed', actual_fee=1)
    assert not gift.resolve('trip', 'paid', actual_fee=3)
    assert gift.resolve('trip', 'paid', actual_fee=1)
    assert gift.reserve(10, 'food', RED, 3)
    assert gift.resolve('food', 'paid')
    assert gift.decide(29 if claimant else 30, claimant=claimant)
    assert not gift.decide(31)
    assert gift.balances == {CASH: 2, RED: 5, BLUE: 8}
    for asset, amount in list(gift.balances.items()):
        assert gift.delivered(asset, claimant or 'alice', amount)
        assert not gift.delivered(asset, claimant or 'alice', amount)
    assert gift.retire(empty=True, settled=True)


@pytest.mark.parametrize('winner,other', [('bob', 'carol'), ('carol', 'bob')])
def test_single_winner_before_delivery_and_no_return(winner, other):
    gift = Gift('alice', 30, MIXED)
    assert gift.decide(29, claimant=winner)
    assert not gift.accepted
    assert not gift.decide(29, claimant=other)
    assert not gift.reserve(29, 'purchase', CASH, 1)
    assert not gift.due(30) and not gift.decide(30)
    assert gift.disposition == ('redeem', winner)
    assert not gift.delivered(CASH, winner, 0, fee=5)
    assert not gift.delivered(CASH, winner, 3)
    assert not gift.accepted
    assert gift.delivered(CASH, winner, 4, fee=1)
    assert gift.accepted and not gift.available(31)


@pytest.mark.parametrize('claimant', [None, 'bob'])
def test_retirement_needs_every_asset_and_final_checks(claimant):
    gift = Gift('alice', 30, MIXED)
    assert gift.decide(30 if claimant is None else 29, claimant=claimant)
    destination = claimant or 'alice'
    assert not gift.delivered(CASH, 'other', 5)
    assert gift.delivered(CASH, destination, 5)
    assert not gift.delivered(CASH, destination, 5)
    assert gift.delivered(RED, destination, 8)
    assert not gift.retire(empty=True, settled=True)
    assert not gift.available(31)
    assert gift.delivered(BLUE, destination, 8)
    assert gift.accepted == bool(claimant)
    assert not gift.retire(empty=False, settled=True)
    assert not gift.retire(empty=True, settled=False)
    assert gift.retire(empty=True, settled=True)
    assert not gift.retire(empty=True, settled=True)
    assert not gift.available(35)


def test_fully_spent_mixed_card_waits_for_final_settlement():
    gift = Gift('alice', 30, MIXED)
    for asset in (CASH, RED):
        assert gift.reserve(1, asset[1], asset, MIXED[asset])
        assert gift.resolve(asset[1], 'paid', empty=True, settled=True)
        assert not gift.retired and gift.available(29)
    assert gift.balances == {BLUE: 8}
    assert gift.reserve(29, 'final', BLUE, 8)
    assert gift.resolve('final', 'paid')
    assert not gift.available(1000) and not gift.retired
    assert not gift.decide(1000, claimant='bob')
    assert not gift.decide(1000)
    assert not gift.retire(empty=False, settled=True)
    assert not gift.retire(empty=True, settled=False)
    assert gift.retire(empty=True, settled=True)
    assert gift.disposition == ('exhausted', None)
    assert not gift.retire(empty=True, settled=True)
    assert not gift.reserve(1001, 'another', CASH, 1)


@pytest.mark.parametrize('asset', [CASH, RED])
def test_final_purchase_retires_immediately_when_empty_and_settled(asset):
    gift = Gift('alice', 30, {asset: 2})
    assert gift.reserve(1, 'last', asset, 1, fee=1)
    assert gift.resolve('last', 'paid', actual_fee=1, empty=True, settled=True)
    assert gift.accepted and gift.retired
    assert gift.disposition == ('exhausted', None)
    assert not gift.available(2) and not gift.decide(30)


@pytest.mark.parametrize('outcome', ['paid', 'failed'])
def test_credit_across_expiry_keeps_original_giver_and_term(outcome):
    gift = Gift('giver', 30, {CASH: 3})
    assert not gift.reserve_credit(30, 'late', RED, 4)
    assert gift.reserve_credit(29, 'incoming', RED, 4)
    assert not gift.resolve('incoming', 'paid')
    assert not gift.resolve_credit('incoming', 'unknown')
    assert not gift.decide(29, claimant='holder') and not gift.decide(30)
    assert not gift.reserve(29, 'sale', CASH, 1)
    assert gift.resolve_credit('incoming', outcome)
    assert not gift.resolve_credit('incoming', outcome)
    assert not gift.accepted and gift.decide(31)
    assert gift.disposition == ('return', 'giver')
    assert gift.balances == ({CASH: 3, RED: 4} if outcome == 'paid' else {CASH: 3})


def test_credit_then_redeem_and_no_refill_after_exhaustion():
    gift = Gift('giver', 30, {RED: 4})
    assert gift.reserve_credit(1, 'add', RED, 2) and gift.resolve_credit('add', 'paid')
    assert not gift.reserve_credit(2, 'add', RED, 2)
    assert gift.reserve(3, 'sale', RED, 6)
    assert not gift.resolve_credit('sale', 'paid')
    assert gift.resolve('sale', 'paid')
    assert not gift.reserve_credit(4, 'another', RED, 1)
    gift = Gift('giver', 30, {CASH: 3})
    assert gift.reserve_credit(1, 'add', RED, 2) and gift.resolve_credit('add', 'paid')
    assert gift.decide(2, claimant='holder') and gift.disposition == ('redeem', 'holder')
    assert gift.balances == {CASH: 3, RED: 2}
    assert not gift.reserve_credit(3, 'after', CASH, 1)
