"""Offline 0003 rehearsals. All bearer rows are synthetic and pending."""
from contextlib import closing
import os
import sqlite3

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.engine import make_url

from app import db_migrations as runner, postgres_migrations as pg
from app.custody import CustodyStore, resolve_wallet_owner
from app.database import StorageError, postgres_engine
from app.db_diagnostics import SchemaValidationError
from app.migrations import bearer, wallet_bindings
from app.migrations.baseline import SchemaMismatch
from app.pos_store import POSStore, POSDenied
from app.postgres_import import import_database, verify_database
from test_wallet_bindings import ACTIVE, OTHER, USER, seed, bindings, snapshot, assert_preserved

OWNER = 'bearer:' + 'b' * 64


def bound(tmp_path, key):
    store = CustodyStore(tmp_path, key)
    refs = seed(store)
    runner.upgrade(store.path, tmp_path / 'pre-bindings', bindings=True)
    return CustodyStore(tmp_path, key, explicit_bindings=True), refs


def migrate(store):
    return runner.upgrade(store.path, store.path.parent / 'pre-bearer', bearer_storage=True)


def marker(store):
    terminal = POSStore(store, 'https://pos.invalid').provision(ACTIVE, 'Test').split('.')[1]
    with closing(store.connect()) as db, db:
        db.execute("INSERT INTO wallets VALUES(?,?,?,'pending',NULL,0)",
                   (OWNER, 'test-only', store.seal(OWNER, {'npub': 'test'})))
        db.execute('INSERT INTO bearer_wallets VALUES(?,1)', (OWNER,))
        db.execute("""INSERT INTO bearer_issuances VALUES('gift',?,?,'request',?,NULL,'pending',1,10)""",
                   (OWNER, ACTIVE, terminal))
        db.execute("INSERT INTO bearer_funding VALUES('gift','cash:sat','op',9,1,'approved',NULL)")


def test_sqlite_0003_preserves_existing_wallets_and_backup(tmp_path):
    key = Fernet.generate_key()
    store, refs = bound(tmp_path, key)
    before = snapshot(store)
    result = migrate(store)
    assert result['bindings'] == 2 and result['bearer_wallets'] == 0
    assert runner.check(result['backup'])['revision'] == wallet_bindings.REVISION
    assert runner.check(store.path, preflight=True)['wallets'] == {'active': 1, 'pending': 1}
    restarted = CustodyStore(tmp_path, key, explicit_bindings=True)
    assert restarted.database.has_bearer_storage
    with closing(restarted.connect()) as db:
        for table in bearer.TABLES:
            assert not db.execute('SELECT 1 FROM ' + table.name).fetchone()
    assert_preserved(restarted, before, *refs)
    with pytest.raises(StorageError):
        restarted.insert(OWNER, {'npub': 'test'}, 'pending')
    assert runner.check(store.path)['bindings'] == 3
    with pytest.raises(SchemaMismatch):
        migrate(restarted)


def test_missing_link_is_never_converted_to_bearer(tmp_path):
    key = Fernet.generate_key()
    store = CustodyStore(tmp_path, key)
    with pytest.raises(SchemaMismatch):
        migrate(store)
    store, _ = bound(tmp_path, key)
    with closing(store.connect()) as db, db:
        db.execute('DELETE FROM wallet_bindings WHERE owner=?', (ACTIVE,))
    with pytest.raises(SchemaValidationError):
        migrate(store)
    assert not (tmp_path / 'pre-bearer').exists()


def test_failed_sqlite_ddl_rolls_back(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    store, _ = bound(tmp_path, key)
    before = snapshot(store), bindings(store)

    def stop(*args):
        raise RuntimeError('after DDL')

    monkeypatch.setattr(bearer, 'check_storage', stop)
    with pytest.raises(RuntimeError, match='after DDL'):
        migrate(store)
    assert runner.check(store.path)['revision'] == wallet_bindings.REVISION
    assert (snapshot(store), bindings(store)) == before


@pytest.mark.parametrize('fault', [
    'DELETE FROM wallet_bindings',
    'DELETE FROM bearer_wallets',
    "UPDATE wallets SET status='active' WHERE owner LIKE 'bearer:%'",
    "INSERT INTO wallet_bindings SELECT owner,owner FROM bearer_wallets",
])
def test_classification_is_explicit_and_pending_only(tmp_path, fault):
    key = Fernet.generate_key()
    store, _ = bound(tmp_path, key)
    migrate(store)
    store = CustodyStore(tmp_path, key, explicit_bindings=True)
    marker(store)
    result = runner.check(store.path, preflight=True)
    assert result['bindings'] == 2 and result['bearer_wallets'] == 1
    restarted = CustodyStore(tmp_path, key, explicit_bindings=True)
    assert resolve_wallet_owner(restarted.principal(dict(USER, owner=OWNER))) == ACTIVE
    assert resolve_wallet_owner(restarted.principal(dict(USER, sub='carol', owner=OWNER))) == OTHER
    with pytest.raises(StorageError):
        restarted.acquire(OWNER)
    with pytest.raises(StorageError):
        restarted.release(OWNER, 'fixture', active=True)
    with pytest.raises(POSDenied):
        POSStore(restarted, 'https://pos.invalid').provision(OWNER, 'Denied')
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute(fault)
    with pytest.raises(ValueError):
        runner.check(store.path)
    for mode in (False, True):
        with pytest.raises(ValueError):
            CustodyStore(tmp_path, key, explicit_bindings=mode)


def test_issuance_and_funding_constraints(tmp_path):
    key = Fernet.generate_key()
    store, _ = bound(tmp_path, key)
    migrate(store)
    store = CustodyStore(tmp_path, key)
    marker(store)
    with closing(store.connect()) as db:
        for query in (
            "INSERT INTO bearer_wallets VALUES('personal',2)",
            "UPDATE bearer_issuances SET funder='unknown'",
            "UPDATE bearer_issuances SET expires_at=created_at",
            "UPDATE bearer_issuances SET state='bogus'",
            "UPDATE bearer_issuances SET card_id='unknown'",
            "INSERT INTO bearer_funding VALUES('gift','cash:sat','op2',1,0,'approved',NULL)",
            "INSERT INTO bearer_funding VALUES('gift','other','op',1,0,'approved',NULL)",
            "UPDATE bearer_funding SET state='received'",
            "UPDATE bearer_funding SET amount=1.5",
            "UPDATE bearer_funding SET amount=0",
            "UPDATE bearer_funding SET fee_limit=-1",
        ):
            with pytest.raises(sqlite3.IntegrityError), db:
                db.execute(query)


def test_postgres_0003_upgrade_rollback_runtime_and_import(tmp_path, monkeypatch):
    admin = os.getenv('OAKGATE_BEARER_TEST_ADMIN_URL')
    runtime = os.getenv('OAKGATE_BEARER_TEST_URL')
    if not admin or not runtime:
        pytest.skip('Requires an empty disposable *_bearer_test database')
    target, role = make_url(admin), make_url(runtime)
    assert target.database.endswith('_bearer_test')
    assert target.set(username=role.username, password=role.password) == role
    pg.initialize(admin)  # Requires an empty target before any fixtures can be written.
    engine = postgres_engine(admin)
    name = engine.dialect.identifier_preparer.quote_identifier(role.username)
    key = Fernet.generate_key()
    try:
        with engine.begin() as db:
            db.exec_driver_sql('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            db.exec_driver_sql('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO ' + name)
            db.exec_driver_sql('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO ' + name)
        with pytest.raises(SchemaValidationError):
            pg.upgrade_bearer(admin, role.username)
        pg.upgrade_bindings(admin, role.username)
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            refs = seed(store)
            before = snapshot(store)
        finally:
            store.database.close()

        def fail(*args):
            raise RuntimeError('after grants')

        with monkeypatch.context() as patch:
            patch.setattr(pg, 'verify_bearer_grants', fail)
            with pytest.raises(RuntimeError, match='after grants'):
                pg.upgrade_bearer(admin, role.username)
        with engine.connect() as db:
            assert pg.verify(db) == wallet_bindings.REVISION
        assert pg.upgrade_bearer(admin, role.username) == {'personal': 2, 'bearer': 0}
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            assert_preserved(store, before, *refs)
            assert resolve_wallet_owner(store.principal(USER)) == ACTIVE
            with closing(store.connect()) as db, db, pytest.raises(StorageError):
                db.execute('DELETE FROM bearer_wallets')
        finally:
            store.database.close()
        with engine.begin() as db:
            db.exec_driver_sql('GRANT INSERT ON bearer_funding TO ' + name)
        with pytest.raises(StorageError):
            CustodyStore(tmp_path, key, database_url=runtime)
        with engine.begin() as db:
            db.exec_driver_sql('REVOKE INSERT ON bearer_funding FROM ' + name)
            # Clear only synthetic rows in the initially empty rehearsal database.
            for table in reversed(bearer.schema.sorted_tables):
                db.execute(table.delete())
        local, _ = bound(tmp_path, key)
        migrate(local)
        local = CustodyStore(tmp_path, key)
        marker(local)
        report = import_database(local.path, tmp_path / 'import-backup', admin, writers_stopped=True)
        assert report['revision'] == bearer.REVISION
        assert all(report['tables'][table.name]['rows'] == 1 for table in bearer.TABLES)
        assert verify_database(local.path, admin, writers_stopped=True)['tables'] == report['tables']
        restored = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            assert OWNER not in bindings(restored)
            assert restored.get(OWNER)['status'] == 'pending'
        finally:
            restored.database.close()
    finally:
        engine.dispose()


@pytest.mark.parametrize('provisions', [False, True])
def test_live_session_and_personal_card_survive_storage_upgrade(tmp_path, provisions):
    import asyncio
    from urllib.parse import urlsplit
    from app.identity import ServiceIdentity
    from app.nfc_cards import CardStore
    from test_wallets import setup, login, form

    async def run():
        key = Fernet.generate_key()
        client, sessions, service, backend = setup(tmp_path)
        async with client:
            store = CustodyStore(tmp_path, key)
            runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
            service.store = store = CustodyStore(tmp_path, key, explicit_bindings=True)
            owner = await login(client, sessions)
            store.insert(owner, {'npub': 'existing', 'relay': service.default_relay}, 'active')
            ServiceIdentity(store, '11' * 32)
            terminal = POSStore(store, 'https://pos.invalid').provision(owner, 'Test').split('.')[1]
            cards = CardStore(store, 'https://home.invalid')
            ref = 'test-personal-pair'
            code = urlsplit(cards.start(terminal, ref)['pair_url']).fragment
            cards.approve(code, owner)
            cards.acknowledge_pin(code, owner)
            tag = cards.prepare(terminal, ref)['payload']
            cards.verify(terminal, ref, tag)
            authority = cards.balance_authority(terminal, tag)
            before = snapshot(store), bindings(store)
            migrate(store)
            if provisions:
                runner.upgrade(store.path, tmp_path / 'pre-provisioning', provisions=True)
            service.store = CustodyStore(tmp_path, key, explicit_bindings=True)
            assert CardStore(service.store, cards.origin).balance_authority(terminal, tag) == authority
            assert '1,234' in (await client.get('/account')).text
            assert (snapshot(service.store), bindings(service.store)) == before
            other = await login(client, sessions, issuer='https://different.example')
            assert 'Connect my Acorn' in (await client.get('/account', params={'owner': owner})).text
            backend.down = True
            assert (await client.post('/account/acorn/create', data=form())).status_code == 503
            assert bindings(service.store) == {owner: owner, other: other}
            backend.down = False
            assert (await client.post('/account/acorn/retry', data=form())).status_code == 303
            assert service.store.get(other)['status'] == 'active' and backend.created == 1
            assert CardStore(service.store, cards.origin).balance_authority(terminal, tag) == authority

    asyncio.run(run())
