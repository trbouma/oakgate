"""Offline funding previews use initialized custody records and never send."""
import asyncio
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

from cryptography.fernet import Fernet
import pytest

from app.gift_funding import quote_prepared
from app.gift_provisioning import asset_key, configured_provisioner
from app.wallets import WalletService
from test_gift_provisioning import (ACTIVE, CASH, RED, enable, fake_backend, form,
                                   PATH, signed_in, sqlite_store)
from test_wallet_bindings import OTHER, bindings, snapshot


def test_stored_funding_preview(tmp_path, monkeypatch):
    monkeypatch.setattr('app.gift_funding.require_restore', AsyncMock())
    enable(monkeypatch)
    store = sqlite_store(tmp_path, Fernet.generate_key())
    backend = fake_backend()
    backend.mint = 'https://cash.invalid'
    provisioner = configured_provisioner(WalletService(store, backend))
    limits = {asset_key(CASH): 2, asset_key(RED): 0}

    def quote(mint, unit, amount, *, max_fee):
        return SimpleNamespace(mint=mint, unit=unit, recipient_amount=amount, max_fee=max_fee,
                               total_fee=max_fee, debit=amount + max_fee, residual=10)

    async def run():
        async with await signed_in(store, backend) as client:
            response = await client.post(PATH, data=form([CASH, RED]))
            assert response.status_code == 200
            ident = response.json()['id']
        before = snapshot(store), bindings(store)
        accounts = {}

        def open_wallet(material):
            name = material['npub']
            if name not in accounts:
                accounts[name] = SimpleNamespace(
                    pubkey_hex=name, home_relay=material['relay'], public_identity=lambda: {'npub': name},
                    _load_proofs=AsyncMock(), quote_clear_funding=AsyncMock(side_effect=quote),
                    quote_cash_funding=AsyncMock(side_effect=lambda m, n, **kw: quote(m, 'sat', n, **kw)),
                    send_recoverable_funding=AsyncMock())
            return accounts[name]

        backend.wallet = open_wallet
        for account, gift_id in [(OTHER, ident), (ACTIVE, '0' * 32)]:
            with pytest.raises(ValueError, match='unavailable'):
                await quote_prepared(provisioner, account, gift_id, limits)
        assert not accounts
        for invalid in [{}, {'cash:sat': 1}, dict(limits, extra=0), dict(limits, **{'cash:sat': True})]:
            with pytest.raises(ValueError, match='fee limit'):
                await quote_prepared(provisioner, ACTIVE, ident, invalid)
        plan = await quote_prepared(provisioner, ACTIVE, ident, limits)
        giver = accounts['fixture-a']
        giver.quote_cash_funding.assert_awaited_once_with(backend.mint, CASH['amount'], max_fee=2)
        giver.quote_clear_funding.assert_awaited_once_with(RED['mint'], RED['unit'], RED['amount'], max_fee=0)
        assert plan.source == 'fixture-a' and plan.destination == 'npub-test'
        assert len({leg.operation for leg in plan.legs}) == 2
        second = await quote_prepared(provisioner, ACTIVE, ident, limits)
        assert second == plan
        with pytest.raises(ValueError, match='terms changed'):
            await plan.submit(None, giver, giver, plan.legs[0])
        for wallet in accounts.values():
            wallet.send_recoverable_funding.assert_not_awaited()
        assert before == (snapshot(store), bindings(store))
        with closing(store.connect()) as db, db:
            assert db.execute('SELECT count(*) FROM bearer_funding').fetchone()[0] == 0
            db.execute('UPDATE bearer_provisions SET initialized_at=NULL WHERE id=?', (ident,))
        with pytest.raises(ValueError, match='unavailable'):
            await quote_prepared(provisioner, ACTIVE, ident, limits)

    asyncio.run(run())
