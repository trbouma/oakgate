"""Explicit offline suite. Use OakGate's installed Acorn with sibling mint fixtures."""
import asyncio
from dataclasses import replace
from pathlib import Path
import socket
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.fernet import Fernet

from acorn import acorn as module
from acorn.acorn import AmbiguousSwapError
from acorn.outbox import TransferJournal
from trials.gift_lifecycle import Gift
from trials.gift_settlement import BLUE, CASH, RED, RELAY, TrialWallets


@pytest.fixture
def lab(tmp_path, monkeypatch, request):
    def offline(*args, **kwargs):
        raise AssertionError('Network disabled in gift settlement trial')

    monkeypatch.setattr(socket.socket, 'connect', offline)
    monkeypatch.setattr(socket, 'getaddrinfo', offline)
    # Acorn and the OakGate adapter are imported above, before fixture discovery.
    sibling = Path(__file__).resolve().parents[2] / 'safebox-acorn'
    request.config.addinivalue_line('markers', 'asyncio: used by sibling Acorn fixtures')
    with monkeypatch.context() as imports:
        imports.syspath_prepend(str(sibling))
        from tests.unit.test_sweep_restore import LocalMint, MemoryPool

    monkeypatch.setattr(module, 'ClientPool', lambda relays, **kw: MemoryPool(relays))
    monkeypatch.setattr(MemoryPool, 'events', [])
    mints = {}
    for mint, unit in (CASH, RED, BLUE):
        fixture = LocalMint(unit)
        fixture.url = mint
        mints[mint] = fixture
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: mints[str(request.url).split('/v1/')[0]].handle(request))
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: client(transport=transport, **kw))
    key = Fernet.generate_key()
    path = tmp_path / 'journal'
    TransferJournal(path, key, create=True)
    wallets = TrialWallets()
    state = {role: dict(proofs=[], info={}, history=[]) for role in wallets.material}
    original = wallets.open

    def reopen(role):
        w = original(role)
        data = state[role]

        def reload_cash():
            w.proofs = list(data['proofs'])
            w.known_mints = {p.id: CASH[0] for p in w.proofs}
            w.balance = sum(p.amount for p in w.proofs)

        reload_cash()
        w._load_proofs = AsyncMock(side_effect=reload_cash)
        w.write_proofs = AsyncMock(side_effect=lambda: data.update(proofs=list(w.proofs)))
        w.add_proofs_obj = AsyncMock(side_effect=lambda proofs, **kw: data['proofs'].extend(proofs))
        w.get_wallet_info = AsyncMock(side_effect=lambda label, **kw: data['info'].get(label))
        w.set_wallet_info = AsyncMock(side_effect=lambda label, value, **kw: data['info'].update({label: value}))
        w.get_tx_history = AsyncMock(side_effect=lambda: data['history'])
        w.add_tx_history = AsyncMock(side_effect=lambda **entry: data['history'].append(entry))
        w._require_reachable_transfer_relays = AsyncMock(return_value=[RELAY])
        for name in ('acquire_lock', 'release_lock', '_preflight_proof_persistence',
                     '_maybe_maintain_received_proofs', '_require_resolved_pending_melts',
                     '_reconcile_spent_proofs_locked', '_upsert_pending_swap', '_remove_pending_swap'):
            setattr(w, name, AsyncMock())
        w._load_pending_swaps = AsyncMock(return_value=[])
        return w

    monkeypatch.setattr(wallets, 'open', reopen)
    return wallets, mints, lambda: TransferJournal(path, key)


async def seed(wallets, mints, assets):
    giver = wallets.open('giver')
    for mint, unit in assets:
        proof = mints[mint].seed()
        if unit == 'sat':
            await giver.add_proofs_obj([proof])
        else:
            await giver.add_clear_proof_event(mint=mint, unit=unit, proofs=[proof])


async def balances(wallets, role):
    w = wallets.open(role)
    rows = await w.get_clear_balances()
    values = {(row['mint'], row['unit']): row['amount'] for row in rows}
    if w.proofs:
        values[CASH] = sum(p.amount for p in w.proofs)
    return values


@pytest.mark.parametrize('assets', [(CASH,), (RED,), (RED, BLUE), (CASH, RED, BLUE)])
@pytest.mark.parametrize('action', ['redeem', 'return'])
def test_round_trip(lab, assets, action):
    wallets, mints, journal = lab

    async def run():
        await seed(wallets, mints, assets)
        gift = Gift('giver', deadline=30)
        funded = {asset: 5 if asset == CASH else 8 for asset in assets}
        delivered = {asset: 1 if asset == CASH else 8 for asset in assets}
        retained = {asset: 7 if asset == CASH else 8 for asset in assets}
        events = set()
        for purpose, amounts in [('fund', funded), (action, delivered)]:
            if purpose == 'redeem':
                assert gift.decide(29, assets, claimant='holder')
            elif purpose == 'return':
                assert gift.decide(30, assets)
            plan = await wallets.plan(purpose, amounts, 5, journal=journal())
            for t in plan:
                if purpose != 'fund':
                    assert gift.disposition == (purpose, t.destination)
                asset = (t.leg.mint, t.leg.unit)
                mint = mints[t.leg.mint]
                count = mint.count
                mint.interrupt = True
                with pytest.raises(AmbiguousSwapError):
                    await wallets.submit(journal(), t)
                assert journal().status(wallets.open(t.source), t.operation)['state'] == 'swapping'
                assert mint.count == count + 1
                if purpose != 'fund':
                    assert not gift.retire(empty=True, settled=True)
                result = await wallets.recover(journal(), t)
                assert result['state'] == 'confirmed'
                assert result['event_id'] not in events
                events.add(result['event_id'])
                assert await wallets.recover(journal(), t) == result
                assert mint.count == count + 2
                assert t.leg.balance == amounts[asset] + t.leg.sender_fee + t.leg.receiver_fee + t.leg.residual
                expected = amounts[asset] + (retained[asset] if purpose == 'return' else 0)
                assert (await balances(wallets, t.destination))[asset] == expected
                if purpose != 'fund':
                    assert gift.delivered(asset, t.destination)
            assert wallets.funding_confirmed(journal())
            assert await balances(wallets, plan[0].source) == (retained if purpose == 'fund' else {})
            expected = {a: amounts[a] + (retained[a] if purpose == 'return' else 0) for a in assets}
            assert await balances(wallets, plan[0].destination) == expected
        with pytest.raises(ValueError, match='unavailable'):
            await wallets.plan('return' if action == 'redeem' else 'redeem', delivered, 5, journal=journal())
        if action == 'redeem':
            assert await balances(wallets, 'giver') == retained
        else:
            assert await balances(wallets, 'holder') == {}
        assert gift.retire(empty=not await balances(wallets, 'gift'), settled=len(events) == 2 * len(assets))
    asyncio.run(run())


def test_reject_unfundable_batch_before_any_debit(lab):
    wallets, mints, _ = lab

    async def run():
        await seed(wallets, mints, (CASH, RED))
        for amounts, limit in [({CASH: 5, RED: 17}, 5), ({CASH: 17}, 5), ({CASH: 5}, 3)]:
            with pytest.raises(ValueError):
                await wallets.plan('fund', amounts, limit)
        assert await balances(wallets, 'giver') == {CASH: 16, RED: 16}
        assert all(m.count == 0 for m in mints.values())
    asyncio.run(run())


def test_mixed_interruption_freezes_only_unresolved_leg(lab):
    wallets, mints, journal = lab

    async def run():
        await seed(wallets, mints, (CASH, RED))
        batch = await wallets.plan('fund', {CASH: 5, RED: 8}, 4)
        cash, red = sorted(batch, key=lambda t: t.leg.unit != 'sat')
        mints[CASH[0]].interrupt = False
        assert (await wallets.submit(journal(), cash))['state'] == 'submitted'
        await wallets.recover(journal(), cash)
        with pytest.raises(AmbiguousSwapError):
            await wallets.submit(journal(), red)
        assert not wallets.funding_confirmed(journal())
        with pytest.raises(ValueError, match='unavailable'):
            await wallets.plan('return', {CASH: 7}, 4, journal=journal())
        mint = mints[RED[0]]
        mint.damage = 'partial'
        with pytest.raises(RuntimeError):
            await wallets.recover(journal(), red)
        assert await balances(wallets, 'gift') == {CASH: 5}
        assert journal().status(wallets.open('giver'), red.operation)['state'] == 'swapping'
        with pytest.raises(ValueError):
            await wallets.submit(journal(), replace(red, destination='holder'))
        with pytest.raises(ValueError):
            await wallets.submit(journal(), replace(red, operation='replacement'))
        assert mint.count == 1
        mint.damage = None
        await wallets.recover(journal(), red)
        assert await balances(wallets, 'gift') == {CASH: 5, RED: 8}
        assert wallets.funding_confirmed(journal())
        assert mint.count == mints[CASH[0]].count == 2
    asyncio.run(run())


@pytest.mark.parametrize('boundary', ['submitted', 'confirmed'])
def test_lost_acknowledgment_reuses_event(lab, monkeypatch, boundary):
    wallets, mints, journal = lab
    mint = mints[RED[0]]
    mint.interrupt = False
    advance = TransferJournal._advance

    def stop(self, row, state, **data):
        if state == boundary:
            raise InterruptedError('Acknowledgment lost')
        return advance(self, row, state, **data)

    async def run():
        await seed(wallets, mints, (RED,))
        transfer, = await wallets.plan('fund', {RED: 16}, 0)
        with monkeypatch.context() as patch:
            patch.setattr(TransferJournal, '_advance', stop)
            with pytest.raises(InterruptedError):
                await wallets.submit(journal(), transfer)
                await wallets.recover(journal(), transfer)
        event = journal().status(wallets.open('giver'), transfer.operation)['event_id']
        assert event and (await wallets.recover(journal(), transfer))['event_id'] == event
        assert mint.count == 2
        assert await balances(wallets, 'gift') == {RED: 16}
        assert await balances(wallets, 'giver') == {}
    asyncio.run(run())


def test_changed_cash_fee_requires_review(lab):
    wallets, mints, journal = lab

    async def run():
        await seed(wallets, mints, (CASH,))
        transfer, = await wallets.plan('fund', {CASH: 5}, 4)
        mints[CASH[0]].fee = 0
        with pytest.raises(ValueError, match='changed'):
            await wallets.submit(journal(), transfer)
        assert mints[CASH[0]].count == 0
        assert await balances(wallets, 'giver') == {CASH: 16}
        assert not wallets.funding_confirmed(journal())
    asyncio.run(run())


def test_same_amount_different_issuers_and_gifts(lab):
    wallets, mints, journal = lab

    async def run():
        await seed(wallets, mints, (RED, BLUE))
        first = await wallets.plan('fund', {RED: 8, BLUE: 8}, 0)
        assert len({leg.operation for leg in first}) == 2
        red = next(t for t in first if t.leg.mint == RED[0])
        mints[RED[0]].interrupt = False
        await wallets.submit(journal(), red)
        await wallets.recover(journal(), red)
        assert await balances(wallets, 'gift') == {RED: 8}
        assert await balances(wallets, 'giver') == {RED: 8, BLUE: 16}
        assert not wallets.funding_confirmed(journal())
        assert mints[BLUE[0]].count == 0
        from app.gift_funding import GiftFunding
        from app.gift_provisioning import asset_key
        item = dict(asset='clear', mint=RED[0], unit=RED[1], amount=8)
        second = await GiftFunding.plan(
            dict(id='1' * 32, state='initialized', assets=[item]),
            wallets.open('giver'), wallets.open('holder'), cash_mint=CASH[0],
            fee_limits={asset_key(item): 0})
        assert second.legs[0].operation != red.operation
        assert not second.confirmed(journal(), wallets.open('giver'), wallets.open('holder'))
    asyncio.run(run())


def test_mixed_gift_requires_restore_on_every_mint(lab):
    wallets, mints, _ = lab

    async def run():
        await seed(wallets, mints, (CASH, RED))
        mints[RED[0]].supported = False
        with pytest.raises(ValueError, match='NUT-09'):
            await wallets.plan('fund', {CASH: 5, RED: 8}, 4)
        assert wallets.funding is None
        assert all(m.count == 0 for m in mints.values())
        assert await balances(wallets, 'giver') == {CASH: 16, RED: 16}
    asyncio.run(run())
