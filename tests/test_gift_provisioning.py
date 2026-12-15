"""Phase 5C. Only the test harness exposes an HTTP action."""
import asyncio
from contextlib import closing
import json
import os
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import Request
from sqlalchemy.engine import make_url

from app import db_migrations as runner, postgres_migrations as pg
from app.config import AuthSettings
from app.custody import CustodyStore
from app.database import StorageError, postgres_engine
from app.ecash import EcashReceiver
from app.gift_provisioning import configured_provisioner
from app.main import create_app
from app.migrations import bearer, provisioning
from app.pos_store import POSDenied, POSStore
from app.postgres_import import import_database, verify_database
from app.sessions import MemoryStore
from app.wallets import AcornBackend, WalletService, DEFAULT_RELAY
from test_bearer_storage import bound, migrate, marker
from test_wallet_bindings import bindings, snapshot, USER, ACTIVE, seed
from test_wallets import Backend, login

CASH = {'asset': 'cash', 'amount': 100}
RED = {'asset': 'clear', 'mint': 'https://red.invalid', 'unit': 'credit', 'amount': 10}
BLUE = dict(RED, mint='https://blue.invalid', amount=3)
LIMITS = [dict(CASH, amount=2000), dict(RED, amount=50), BLUE]
PATH = '/test-only/gift-prepare'


def form(plan, **kwargs):
    return dict({'csrf': 'csrf-test', 'request_key': 'test-request-0001', 'assets': json.dumps(plan)}, **kwargs)


def enable(monkeypatch):
    monkeypatch.setenv('OAKGATE_GIFT_PREPARATION', 'true')
    monkeypatch.setenv('OAKGATE_GIFT_LIMITS', json.dumps(LIMITS))


def fixture_relay(store):
    with closing(store.connect()) as db, db:
        material = {'npub': 'fixture-a', 'relay': DEFAULT_RELAY}
        db.execute('UPDATE wallets SET encrypted=? WHERE owner=?', (store.seal(ACTIVE, material), ACTIVE))


def sqlite_store(root, key):
    old, _ = bound(root, key)
    fixture_relay(old)
    migrate(old)
    runner.upgrade(old.path, root / 'before-provisioning', provisions=True)
    return CustodyStore(root, key, explicit_bindings=True)


def harness(store, backend):
    sessions = MemoryStore()
    service = WalletService(store, backend)
    settings = AuthSettings('https://oakgate.example', client_secret='test')
    app = create_app(settings=settings, store=sessions, wallets=service)
    assert app.state.gift_provisioning
    assert not any('gift' in getattr(route, 'path', '') for route in app.routes)

    @app.post(PATH)
    async def perform(request: Request):
        return await app.state.gift_provisioning.prepare(request)

    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=settings.origin), sessions


def fake_backend():
    backend = Backend()
    backend.balance = AsyncMock(return_value=1234)
    backend.clear_balances = AsyncMock(return_value=[
        dict(RED, keysets=[{'amount': 4, 'keyset': 'x'}, {'amount': 6, 'keyset': 'y'}]), BLUE])
    return backend


async def signed_in(store, backend):
    client, sessions = harness(store, backend)
    assert await login(client, sessions, sub=USER['sub'], issuer=USER['iss']) == ACTIVE
    return client


def test_off_and_old_schema(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    old, _ = bound(tmp_path, key)
    migrate(old)
    enable(monkeypatch)
    assert configured_provisioner(WalletService(CustodyStore(tmp_path, key, explicit_bindings=True))) is None
    runner.upgrade(old.path, tmp_path / 'backup', provisions=True)
    assert configured_provisioner(WalletService(CustodyStore(tmp_path, key))) is None
    service = WalletService(CustodyStore(tmp_path, key, explicit_bindings=True))
    monkeypatch.delenv('OAKGATE_GIFT_PREPARATION')
    assert configured_provisioner(service) is None
    monkeypatch.setenv('OAKGATE_GIFT_PREPARATION', 'true')
    monkeypatch.setenv('OAKGATE_GIFT_LIMITS', '[]')
    assert configured_provisioner(service) is None


async def exercise(store, plan, backend):
    async with await signed_in(store, backend) as client:
        before, links = snapshot(store), bindings(store)
        result = await client.post(PATH, data=form(plan))
        assert result.status_code == 200, result.text
        assert set(result.json()) == {'id', 'state', 'assets'}
        assert result.json()['state'] == 'initialized'
        assert all(item in result.json()['assets'] for item in plan)
        retry = await client.post(PATH, data=form(list(reversed(plan))))
        assert retry.json() == result.json()
        assert (await client.post(PATH, data=form([dict(CASH, amount=1)]))).status_code == 409
        assert 'SECRET' not in result.text and 'bearer:' not in result.text
    assert backend.created == len(backend.initialized) == 1
    assert backend.balance.await_count == int(CASH in plan)
    assert backend.clear_balances.await_count == int(RED in plan)
    assert bindings(store) == links
    after = snapshot(store)
    new = [r for r in after['wallets'] if r['owner'].startswith('bearer:')]
    assert len(new) == 1 and new[0]['status'] == 'pending' and new[0]['lease'] is None
    after['wallets'].remove(new[0])
    assert after == before
    owner = new[0]['owner']
    assert store.get(owner)['material'] == backend.initialized[0]
    with closing(store.connect()) as db:
        assert bearer.check_storage(db.execute) == {'personal': 2, 'bearer': 1}
        for table in ('bearer_funding', 'bearer_issuances', 'nfc_cards', 'ecash_inboxes'):
            assert db.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 0
        row = db.execute('SELECT * FROM bearer_provisions').fetchone()
        assert row['owner'] == owner and row['funder'] == ACTIVE and row['initialized_at']
        assert b'red.invalid' not in row['encrypted_plan']
    assert owner not in EcashReceiver(WalletService(store, backend)).due()
    with pytest.raises(POSDenied):
        POSStore(store, 'https://pos.invalid').provision(owner, 'Forbidden')


@pytest.mark.parametrize('plan', [[CASH], [RED], [CASH, RED, BLUE]])
def test_unfunded_assets_and_isolation(tmp_path, monkeypatch, plan):
    enable(monkeypatch)
    store = sqlite_store(tmp_path, Fernet.generate_key())
    asyncio.run(exercise(store, plan, fake_backend()))


def test_reject_invalid_unavailable_and_unauthorized(tmp_path, monkeypatch):
    enable(monkeypatch)
    store = sqlite_store(tmp_path, Fernet.generate_key())
    backend = fake_backend()

    async def run():
        client, sessions = harness(store, backend)
        before = snapshot(store)
        async with client:
            assert (await client.post(PATH, data=form([RED]), headers={'Authorization': 'Bearer POS'})).status_code == 401
            for sub in ('bob', 'carol'):
                await login(client, sessions, sub=sub, issuer=USER['iss'])
                assert (await client.post(PATH, data=form([RED]))).status_code == 403
            await login(client, sessions, sub=USER['sub'], issuer=USER['iss'])
            assert (await client.post(PATH, data=form([RED], csrf='bad'))).status_code == 403
            assert (await client.post(PATH, data=form([RED], owner=ACTIVE))).status_code == 400
            ambiguous = '[{"asset":"cash","amount":100,"amount":10}]'
            assert (await client.post(PATH, data=form([], assets=ambiguous))).status_code == 400
            for plan in ([], [CASH, CASH], [RED, dict(RED, mint=RED['mint']+'/')],
                         [dict(RED, amount=True)], [dict(CASH, amount=1.5)], [dict(CASH, amount=0)],
                         [dict(RED, unit='CREDIT')], [dict(RED, mint='https://other.invalid')],
                         [dict(BLUE, amount=4)], [dict(CASH, amount=2001)]):
                assert (await client.post(PATH, data=form(plan))).status_code == 400
            for plan in ([CASH, dict(RED, amount=11)], [dict(CASH, amount=1235)]):
                assert (await client.post(PATH, data=form(plan))).status_code == 409
            assert backend.created == 0 and snapshot(store) == before
    asyncio.run(run())


def test_retry_after_interrupted_relay_and_restart(tmp_path, monkeypatch):
    enable(monkeypatch)
    key = Fernet.generate_key()
    store = sqlite_store(tmp_path, key)
    backend = fake_backend()
    backend.down = True

    async def run():
        async with await signed_in(store, backend) as client:
            response = await client.post(PATH, data=form([RED]))
            assert response.status_code == 503 and 'SECRET' not in response.text
        with closing(store.connect()) as db:
            assert db.execute('SELECT initialized_at FROM bearer_provisions').fetchone()[0] is None
        restarted = CustodyStore(tmp_path, key, explicit_bindings=True)
        backend.down = False
        async with await signed_in(restarted, backend) as client:
            assert (await client.post(PATH, data=form([RED]))).status_code == 200
        assert backend.created == 1 and backend.initialized[0] == backend.initialized[1]
    asyncio.run(run())


def test_concurrent_retry_and_transaction_failure(tmp_path, monkeypatch):
    enable(monkeypatch)
    store = sqlite_store(tmp_path, Fernet.generate_key())
    backend = fake_backend()

    async def run():
        ready, release = asyncio.Event(), asyncio.Event()

        async def initialize(material):
            ready.set()
            await release.wait()
            return 0

        backend.initialize = initialize
        async with await signed_in(store, backend) as client:
            with closing(store.connect()) as db, db:
                db.execute("""CREATE TRIGGER fail BEFORE INSERT ON bearer_provisions
                    BEGIN SELECT RAISE(ABORT,'injected'); END""")
            before = snapshot(store)
            assert (await client.post(PATH, data=form([CASH]))).status_code == 503
            assert snapshot(store) == before
            with closing(store.connect()) as db, db:
                assert db.execute('SELECT count(*) FROM bearer_wallets').fetchone()[0] == 0
                db.execute('DROP TRIGGER fail')
            pending = asyncio.create_task(client.post(PATH, data=form([CASH])))
            await asyncio.wait_for(ready.wait(), 5)
            assert (await client.post(PATH, data=form([CASH]))).status_code == 409
            release.set()
            assert (await pending).status_code == 200
            assert (await client.post(PATH, data=form([CASH]))).status_code == 200
            assert backend.created == 2  # One failed transaction and one durable gift.
    asyncio.run(run())


def test_acorn_preparation_with_offline_relay(tmp_path, monkeypatch):
    enable(monkeypatch)
    store = sqlite_store(tmp_path, Fernet.generate_key())
    backend = AcornBackend('https://mint.invalid')
    backend.balance = AsyncMock(return_value=150)
    original = backend.wallet
    def wallet(material):
        acorn = original(material)
        acorn.get_wallet_info = AsyncMock(return_value=None)
        acorn.set_wallet_info = AsyncMock()
        acorn.load_data = AsyncMock()
        acorn.get_balance = lambda: 0
        return acorn
    backend.wallet = wallet

    async def run():
        async with await signed_in(store, backend) as client:
            assert (await client.post(PATH, data=form([CASH]))).status_code == 200
        with closing(store.connect()) as db:
            owner = db.execute('SELECT owner FROM bearer_wallets').fetchone()[0]
        material = store.get(owner)['material']
        assert WalletService(store, backend).recovery_details(material)['phrase'] == material['phrase']
    asyncio.run(run())


def test_offline_upgrade_preserves_0003_and_rolls_back(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    old, _ = bound(tmp_path, key)
    with pytest.raises(ValueError, match='0003'):
        runner.upgrade(old.path, tmp_path / 'early', provisions=True)
    migrate(old)
    store = CustodyStore(tmp_path, key, explicit_bindings=True)
    marker(store)

    def all_rows():
        with closing(store.connect()) as db:
            return {name: [tuple(r) for r in db.execute('SELECT * FROM ' + name)]
                    for name in bearer.schema.tables}

    before = all_rows()
    original = provisioning.upgrade_verified
    def interrupt(connection):
        original(connection)
        raise RuntimeError('after DDL')

    with monkeypatch.context() as patch:
        patch.setattr(provisioning, 'upgrade_verified', interrupt)
        with pytest.raises(RuntimeError, match='after DDL'):
            runner.upgrade(store.path, tmp_path / 'interrupted', provisions=True)
    assert runner.check(store.path)['revision'] == bearer.REVISION
    assert all_rows() == before
    runner.upgrade(store.path, tmp_path / 'before', provisions=True)
    assert runner.check(tmp_path / 'before')['revision'] == bearer.REVISION
    assert runner.check(store.path)['revision'] == provisioning.REVISION
    assert all_rows() == before


def test_postgres_provisioning(tmp_path, monkeypatch):
    admin = os.getenv('OAKGATE_PROVISION_TEST_ADMIN_URL')
    runtime = os.getenv('OAKGATE_PROVISION_TEST_URL')
    if not admin or not runtime:
        pytest.skip('Requires an empty disposable *_provision_test database')
    target, role = make_url(admin), make_url(runtime)
    assert target.database.endswith('_provision_test')
    assert target.set(username=role.username, password=role.password) == role
    pg.initialize(admin)
    engine = postgres_engine(admin)
    name = engine.dialect.identifier_preparer.quote_identifier(role.username)
    key = Fernet.generate_key()
    enable(monkeypatch)
    try:
        with engine.begin() as db:
            db.exec_driver_sql('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            db.exec_driver_sql('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO ' + name)
            db.exec_driver_sql('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO ' + name)
        pg.upgrade_bindings(admin, role.username)
        pg.upgrade_bearer(admin, role.username)
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            seed(store)
            fixture_relay(store)
            before = snapshot(store), bindings(store)
            assert configured_provisioner(WalletService(store)) is None
        finally:
            store.database.close()

        def interrupt(*args):
            raise RuntimeError('after grants')

        with monkeypatch.context() as patch:
            patch.setattr(pg, 'verify_provisioning_grants', interrupt)
            with pytest.raises(RuntimeError, match='after grants'):
                pg.upgrade_provisioning(admin, role.username)
        with engine.connect() as db:
            assert pg.verify(db) == bearer.REVISION
            pg.verify_bearer_grants(db, role.username)
        assert pg.upgrade_provisioning(admin, role.username) == {'personal': 2, 'bearer': 0}
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            assert (snapshot(store), bindings(store)) == before
            asyncio.run(exercise(store, [CASH, RED, BLUE], fake_backend()))
            for sql in ('DELETE FROM bearer_wallets', 'DELETE FROM bearer_provisions',
                        'DELETE FROM bearer_issuances', 'DELETE FROM bearer_funding',
                        "UPDATE bearer_provisions SET request_key='other'"):
                with pytest.raises(StorageError), closing(store.connect()) as db, db:
                    db.execute(sql)
        finally:
            store.database.close()
        with engine.begin() as db:
            db.exec_driver_sql('GRANT UPDATE (encrypted_plan) ON bearer_provisions TO ' + name)
        with pytest.raises(StorageError):
            CustodyStore(tmp_path, key, database_url=runtime)
        with engine.begin() as db:
            db.exec_driver_sql('REVOKE UPDATE (encrypted_plan) ON bearer_provisions FROM ' + name)
            # This was an empty disposable target. Remove only the fixture rows.
            for table in reversed(provisioning.schema.sorted_tables):
                db.execute(table.delete())
        local = sqlite_store(tmp_path, key)
        asyncio.run(exercise(local, [RED], fake_backend()))
        report = import_database(local.path, tmp_path / 'copy', admin, writers_stopped=True)
        assert report['revision'] == provisioning.REVISION
        assert report['tables']['bearer_provisions']['rows'] == 1
        assert verify_database(local.path, admin, writers_stopped=True)['tables'] == report['tables']
        restored = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            backend = fake_backend()
            async def resume():
                async with await signed_in(restored, backend) as client:
                    assert (await client.post(PATH, data=form([RED]))).status_code == 200
            asyncio.run(resume())
            assert backend.created == 0 and not backend.initialized
        finally:
            restored.database.close()
    finally:
        engine.dispose()


def test_plan_is_scoped_to_funder_and_cannot_replace_a_personal_wallet(tmp_path, monkeypatch):
    enable(monkeypatch)
    store = sqlite_store(tmp_path, Fernet.generate_key())
    backend = fake_backend()
    async def run():
        client, sessions = harness(store, backend)
        async with client:
            await login(client, sessions, sub=USER['sub'], issuer=USER['iss'])
            gift = await client.post(PATH, data=form([CASH]))
            assert gift.status_code == 200
            second = await login(client, sessions, sub=USER['sub'], issuer='https://different.invalid')
            store.insert(second, {'npub': 'second', 'relay': DEFAULT_RELAY}, 'active')
            before = snapshot(store), bindings(store)
            # The synthetic backend reuses the same npub. Its collision must roll back.
            collision = await client.post(PATH, data=form([CASH]))
            assert collision.status_code == 503 and gift.json()['id'] not in collision.text
            assert (snapshot(store), bindings(store)) == before
            backend.prepare = AsyncMock(return_value={'npub': 'fresh', 'relay': DEFAULT_RELAY})
            result = await client.post(PATH, data=form([CASH]))
            assert result.status_code == 200 and result.json()['id'] != gift.json()['id']
            assert bindings(store) == before[1]
    asyncio.run(run())
