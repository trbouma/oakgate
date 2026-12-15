"""Audit 064. Run explicitly from the pinned Acorn checkout with its test fixtures."""
from unittest.mock import AsyncMock

import pytest

from tests.unit import test_clear_wallet_state as clear
from tests.unit import test_ecash_sender_fees as cash


@pytest.mark.asyncio
@pytest.mark.parametrize('fee_ppk, expected', [(0, (16, 0, 16)), (1000, (11, 4, 15))])
async def test_cash_single_quote_limit(monkeypatch, fee_ppk, expected):
    wallet, key = cash.wallet()
    cash.install_mint(monkeypatch, key, fee_ppk)
    quotes = []
    for net in range(1, 17):
        try:
            quote = await wallet.quote_ecash_transfer(net)
        except ValueError as exc:
            assert 'Insufficient balance' in str(exc)
        else:
            quotes.append((net, quote['total_fee'], quote['total_amount']))
    assert quotes[-1] == expected
    assert any(debit == 16 for _, _, debit in quotes) == (fee_ppk == 0)


@pytest.mark.asyncio
async def test_clear_aggregate_is_not_export_capacity(monkeypatch):
    monkeypatch.setattr(clear.MemoryPool, 'events', [])
    monkeypatch.setattr(clear.acorn_module, 'ClientPool', clear.MemoryPool)
    monkeypatch.setattr(clear.acorn_module, 'NIP44Encrypt', clear.PlaintextNip44)
    wallet = clear.wallet()
    wallet.known_mints = {}
    wallet.acquire_lock = AsyncMock()
    wallet.release_lock = AsyncMock()
    wallet.swap_for_payment_multi = AsyncMock(side_effect=AssertionError('unexpected swap'))
    asset = dict(mint='https://clear.one', unit='cmu-one')
    await wallet.add_clear_proof_event(
        **asset, source_receipts=['d' * 64],
        proofs=[clear.proof(4, 'keyset-a', '11'), clear.proof(4, 'keyset-b', '12'),
                clear.proof(2, 'keyset-b', '13')])
    assert (await wallet.get_clear_balances())[0]['amount'] == 10
    with pytest.raises(ValueError, match='one keyset'):
        await wallet.export_clear_token(amount=10, **asset)
    wallet.swap_for_payment_multi.assert_not_awaited()


def test_empty_proof_cache_characterization():
    # Record current behavior only. A future fix should change this assertion to zero.
    wallet, _ = cash.wallet()
    assert wallet.get_balance() == 16
    wallet.proofs = []
    assert wallet.get_balance() == 16
