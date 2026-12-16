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
    original = wallets.wallet

    original_payer = wallets.gift_payer

    def reopen(role, factory=original):
        w = factory(wallets.material[role])
        data = state[role]

        def reload_cash():
            w.proofs = list(data['proofs'])
            w.known_mints = {p.id: CASH[0] for p in w.proofs}
            w.balance = sum(p.amount for p in w.proofs)

        reload_cash()
        w._load_proofs = AsyncMock(side_effect=reload_cash)
        w.load_data = AsyncMock(side_effect=lambda **kw: reload_cash())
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

    def payer(material):
        assert material == wallets.material['gift']
        return reopen('gift', original_payer)
    monkeypatch.setattr(wallets, 'gift_payer', payer)
    def journal():
        return TransferJournal(path, key)

    journal.path, journal.key = path, key
    return wallets, mints, journal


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
        funded = {asset: 5 if asset == CASH else 8 for asset in assets}
        gift = Gift('giver', deadline=30, balances=funded)
        delivered = {asset: 1 if asset == CASH else 8 for asset in assets}
        retained = {asset: 7 if asset == CASH else 8 for asset in assets}
        events = set()
        for purpose, amounts in [('fund', funded), (action, delivered)]:
            if purpose == 'redeem':
                assert gift.decide(29, claimant='holder')
            elif purpose == 'return':
                assert gift.decide(30)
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
                    assert gift.delivered(asset, t.destination, result['recipient_amount'],
                                          fee=t.leg.sender_fee + t.leg.receiver_fee)
                    assert gift.accepted == (purpose == 'redeem')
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
    from tests.unit.test_clear_wallet_state import MemoryPool
    publish = MemoryPool.publish
    accept = module.Acorn.accept_pending_clear_receipt

    def lose_publish_ack(pool, event):
        publish(pool, event)
        if event.kind == 1059:
            raise InterruptedError('Relay acknowledgment lost')

    async def lose_receipt_ack(receiver, event):
        await accept(receiver, event)
        raise InterruptedError('Receipt acknowledgment lost')

    async def run():
        await seed(wallets, mints, (RED,))
        transfer, = await wallets.plan('fund', {RED: 16}, 0)
        with monkeypatch.context() as patch:
            if boundary == 'submitted':
                patch.setattr(MemoryPool, 'publish', lose_publish_ack)
            else:
                patch.setattr(module.Acorn, 'accept_pending_clear_receipt', lose_receipt_ack)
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


async def approved_batch(lab, tmp_path, assets, *, key=None, save=True, account='a' * 64):
    from contextlib import closing
    import json
    import time
    from app import db_migrations
    from app.custody import CustodyStore
    from app.gift_provisioning import GiftProvisioner, parse_plan
    from app.gift_storage import Approval, save_approval
    from app.wallets import WalletService

    wallets, mints, journal = lab
    await seed(wallets, mints, assets)
    key = key or Fernet.generate_key()
    store = CustodyStore(tmp_path, key)
    store.insert(account, wallets.material['giver'], 'active')
    for phase in ('bindings', 'bearer_storage', 'provisions', 'gift_storage'):
        db_migrations.upgrade(store.path, tmp_path / phase, **{phase: True})
    amounts = {a: 5 if a == CASH else 8 for a in assets}
    items = parse_plan(json.dumps([
        dict(asset='cash', amount=n) if a == CASH else
        dict(asset='clear', mint=a[0], unit=a[1], amount=n) for a, n in amounts.items()]))

    def reopen():
        store = CustodyStore(tmp_path, key, explicit_bindings=True)
        return GiftProvisioner(WalletService(store, wallets, default_relay=RELAY), items)

    service = reopen()
    request = 'synthetic-request'
    ident, owner, token = service._reserve(account, request, items, wallets.material['gift'])
    service._finish(account, request, items, owner, token, True)
    wallets.provision_id = ident
    await wallets.plan('fund', amounts, 5)
    def open_material(material):
        role = next(k for k, v in wallets.material.items() if v == material)
        return wallets.open(role)

    wallets.wallet = open_material
    approval = Approval(wallets.funding, 1, 30, int(time.time()))
    if not save:
        return reopen, account, approval
    save_approval(service, account, approval)
    with closing(service.store.connect()) as db:
        assert db.execute('SELECT count(*) FROM gift_transfers').fetchone()[0] == len(assets)
    return reopen, account, approval


@pytest.mark.parametrize('assets', [(CASH,), (RED,), (CASH, RED, BLUE)])
def test_durable_funding(lab, tmp_path, assets):
    from contextlib import closing
    from app.custody import Busy
    from app.gift_settlement import advance_funding
    from app.gift_storage import load_approval

    async def run():
        wallets, mints, journal = lab
        reopen, account, approval = await approved_batch(lab, tmp_path, assets)
        ident = approval.funding.provision_id

        async def advance(recover=True, generation=1):
            service = reopen()
            saved = load_approval(service, account, ident)
            return await advance_funding(service, account, saved, verified_generation=generation,
                                         journal=journal(), recover_only=recover)

        store = reopen().store
        with pytest.raises(ValueError, match='review'):
            await advance(False, 2)
        with pytest.raises(ValueError, match='authorization'):
            await advance()
        lease = store.acquire(account)
        with pytest.raises(Busy):
            await advance(False)
        store.release(account, lease)
        for i, leg in enumerate(approval.funding.legs):
            mint = mints[leg.quote.mint]
            mint.interrupt = True
            with pytest.raises(AmbiguousSwapError):
                await advance(False)
            assert mint.count == 1
            # Same operation and net amount, different approved fee ceiling.
            changed = replace(leg, quote=replace(leg.quote, max_fee=leg.quote.max_fee + 1))
            wrong_plan = replace(approval.funding, legs=(changed,))
            with pytest.raises(ValueError, match='different terms'):
                await wrong_plan.recover(journal(), wallets.open('giver'), wallets.open('gift'), changed)
            assert mint.count == 1
            with pytest.raises(Busy):
                store.acquire(account)
            with closing(store.connect()) as db:
                assert db.execute("SELECT count(*) FROM gift_transfers WHERE state='held'").fetchone()[0] == 1
                assert db.execute('SELECT activated_at FROM gift_lifecycle').fetchone()[0] is None
            assert await advance() == (i == len(assets) - 1)
            assert mint.count == 2
        assert await advance() and await advance(False)
        assert await balances(wallets, 'gift') == {a: 5 if a == CASH else 8 for a in assets}
        assert all(mints[a[0]].count == 2 for a in assets)
        store.release(account, store.acquire(account))
        with closing(store.connect()) as db:
            assert db.execute("""SELECT count(DISTINCT event_id) FROM gift_transfers
                WHERE state='confirmed' AND encrypted_evidence IS NOT NULL""").fetchone()[0] == len(assets)
            assert db.execute("SELECT count(*) FROM wallets WHERE status='pending'").fetchone()[0] == 1

    asyncio.run(run())


@pytest.mark.parametrize('asset', [CASH, RED])
def test_worker_crash_after_delivery(lab, tmp_path, monkeypatch, asset):
    from contextlib import closing
    from app import gift_settlement as worker
    from app.custody import Busy

    async def run():
        wallets, mints, journal = lab
        reopen, account, approval = await approved_batch(lab, tmp_path, (asset,))
        mints[asset[0]].interrupt = False
        lost = []

        def interrupt(*args):
            assert args[-1]['state'] == 'confirmed'
            lost.append(args)
            raise InterruptedError('Crash before SQL commit')

        with monkeypatch.context() as patch:
            patch.setattr(worker, '_record', interrupt)
            with pytest.raises(InterruptedError):
                await worker.advance_funding(reopen(), account, approval, journal=journal(),
                                             verified_generation=1, recover_only=False)
        with pytest.raises(Busy):
            await worker.advance_funding(reopen(), account, approval, journal=journal(), verified_generation=1)
        with closing(reopen().store.connect()) as db, db:
            db.execute('UPDATE gift_transfers SET lease_until=1')
        other = TransferJournal(tmp_path / 'empty', Fernet.generate_key(), create=True)
        with pytest.raises(ValueError, match='journal mismatch'):
            await worker.advance_funding(reopen(), account, approval, journal=other,
                                         verified_generation=1, recover_only=False)
        assert await worker.advance_funding(reopen(), account, approval, journal=journal(), verified_generation=1)
        with pytest.raises(Busy):
            worker._record(*lost[0])
        assert mints[asset[0]].count == 2
        assert await balances(wallets, 'gift') == {asset: 5 if asset == CASH else 8}

    asyncio.run(run())


def test_review_and_delivery_evidence(lab, tmp_path):
    from contextlib import closing
    from app.gift_settlement import advance_funding

    async def run():
        wallets, mints, journal = lab
        reopen, account, approval = await approved_batch(lab, tmp_path, (CASH, RED))
        mints[CASH[0]].interrupt = False
        options = dict(verified_generation=1, recover_only=False)
        with pytest.raises(ValueError, match='review'):
            await advance_funding(reopen(), account, replace(approval, return_days=7), journal=journal(), **options)
        with pytest.raises(ValueError, match='Initialized'):
            await advance_funding(reopen(), 'b' * 64, approval, journal=journal(), **options)
        assert not await advance_funding(reopen(), account, approval, journal=journal(), **options)
        store = reopen().store
        store.release(account, store.acquire(account))
        with pytest.raises(ValueError, match='authorization'):
            await advance_funding(reopen(), account, approval, journal=journal(), verified_generation=1)
        with closing(store.connect()) as db, db:
            db.execute("UPDATE gift_transfers SET event_id='wrong' WHERE state='confirmed'")
        with pytest.raises(ValueError, match='confirmation mismatch'):
            await advance_funding(reopen(), account, approval, journal=journal(), **options)
        assert mints[CASH[0]].count == 2 and mints[RED[0]].count == 0

    asyncio.run(run())


@pytest.mark.parametrize('asset', [CASH, RED])
def test_late_receipt_uses_original_event(lab, tmp_path, monkeypatch, asset):
    from contextlib import closing
    from app.gift_funding import GiftFunding
    from app.gift_settlement import advance_funding

    async def run():
        wallets, mints, journal = lab
        reopen, account, approval = await approved_batch(lab, tmp_path, (asset,))
        mints[asset[0]].interrupt = False
        with monkeypatch.context() as patch:
            patch.setattr(GiftFunding, 'recover', AsyncMock(side_effect=TimeoutError))
            with pytest.raises(TimeoutError):
                await advance_funding(reopen(), account, approval, verified_generation=1,
                                      journal=journal(), recover_only=False)
        with closing(reopen().store.connect()) as db:
            state, event = db.execute('SELECT state,event_id FROM gift_transfers').fetchone()
            assert state == 'submitted' and event
        assert await advance_funding(reopen(), account, approval, verified_generation=1, journal=journal())
        with closing(reopen().store.connect()) as db:
            assert tuple(db.execute('SELECT state,event_id FROM gift_transfers').fetchone()) == ('confirmed', event)
        assert mints[asset[0]].count == 2

    asyncio.run(run())
