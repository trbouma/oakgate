"""Exercise the opt-in mirror against real schema revisions with fake wallets."""
from contextlib import closing
import sqlite3

import pytest
from alembic import command
from cryptography.fernet import Fernet

from app import db_migrations as runner
from app.binding_comparison import compare_binding
from app.custody import CustodyStore, AlreadyConnected, identity_key, resolve_wallet_owner
from app.database import StorageError, cutover_marker
from app.migrations import wallet_bindings
from app.migrations.baseline import OBJECTS, REVISION, SchemaMismatch
from app.payment_store import PaymentStore
from app.request_store import RequestStore

USER = {'iss': 'https://fixture.invalid', 'sub': 'alice'}
ACTIVE = identity_key(USER)
PENDING = identity_key(dict(USER, sub='bob'))
OTHER = identity_key(dict(USER, sub='carol'))


def seed(store):
    store.insert(ACTIVE, {'npub': 'fixture-a'}, 'active')
    store.insert(PENDING, {'npub': 'fixture-b'}, 'pending')
    store.save_handle(ACTIVE, 'alice')
    store.save_handle(OTHER, 'carol', language='fr')
    ticket = RequestStore(store).save(ACTIVE, {'purpose': 'fixture'})
    payment, _ = PaymentStore(store).reserve(ACTIVE, {'amount': 9, 'mint': 'fixture'})
    assert store.acquire(PENDING)
    return ticket, payment['id']


def snapshot(store):
    with closing(store.connect()) as db:
        return {item['name']: [dict(row) for row in db.execute(
            'SELECT * FROM "' + item['name'] + '"').fetchall()]
            for item in OBJECTS if item['type'] == 'table'}


def bindings(store):
    with closing(store.connect()) as db:
        return {row['account_key']: row['owner'] for row in
                db.execute('SELECT account_key,owner FROM wallet_bindings').fetchall()}


def assert_preserved(store, before, ticket, payment):
    assert snapshot(store) == before
    assert bindings(store) == {ACTIVE: ACTIVE, PENDING: PENDING}
    assert store.get(resolve_wallet_owner(USER))['material']['npub'] == 'fixture-a'
    assert store.get(PENDING)['status'] == 'pending'
    assert store.preference(OTHER) == 'carol' and store.get(OTHER) is None
    assert RequestStore(store).get(ACTIVE, ticket)['purpose'] == 'fixture'
    assert PaymentStore(store).get(payment)['owner'] == ACTIVE
    with pytest.raises(AlreadyConnected):
        store.insert(OTHER, {'npub': 'fixture-a'}, 'pending')
    assert OTHER not in bindings(store)
    store.insert(OTHER, {'npub': 'fixture-c'}, 'pending')
    assert bindings(store)[OTHER] == OTHER


@pytest.mark.parametrize('adopted', [False, True])
def test_upgrade_preserves_old_rows_and_mirrors_new_wallets(tmp_path, adopted):
    key = Fernet.generate_key()
    store = CustodyStore(tmp_path, key)
    ticket, payment = seed(store)
    path = store.path
    if adopted:
        runner.upgrade(path, tmp_path / 'baseline-backup')
    before = snapshot(store)
    assert runner.check(path, preflight=True)['wallets'] == {'active': 1, 'pending': 1}
    assert snapshot(store) == before
    assert not store.database.has_bindings
    backup = tmp_path / 'backup'
    assert runner.upgrade(path, backup, bindings=True)['bindings'] == 2
    assert runner.check(backup)['revision'] == (REVISION if adopted else None)
    assert runner.check(path)['revision'] == wallet_bindings.REVISION
    restarted = CustodyStore(tmp_path, key)
    assert_preserved(restarted, before, ticket, payment)
    assert runner.check(path)['bindings'] == 3
    with pytest.raises(SchemaMismatch):
        runner.upgrade(path, tmp_path / 'again', bindings=True)
    assert not (tmp_path / 'again').exists()


def test_reject_nonlegacy_owners_and_fenced_sqlite(tmp_path):
    store = CustodyStore(tmp_path, Fernet.generate_key())
    store.insert('unknown', {'npub': 'other'}, 'active')
    with pytest.raises(ValueError, match='Unexpected legacy'):
        runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
    assert not (tmp_path / 'backup').exists()
    cutover_marker(store.path).touch()
    with pytest.raises(StorageError, match='fenced'):
        runner.upgrade(store.path, tmp_path / 'backup', bindings=True)


def test_rollback_after_backfill(tmp_path, monkeypatch):
    store = CustodyStore(tmp_path, Fernet.generate_key())
    seed(store)
    runner.upgrade(store.path, tmp_path / 'baseline')
    before = snapshot(store)
    original = command.upgrade

    def interrupt(*args):
        original(*args)
        raise RuntimeError('interrupted')

    monkeypatch.setattr(command, 'upgrade', interrupt)
    with pytest.raises(RuntimeError, match='interrupted'):
        runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
    assert runner.check(store.path)['revision'] == REVISION
    assert before == snapshot(store)


def test_binding_failure_rolls_back_wallet_and_drift_never_grants_access(tmp_path):
    key = Fernet.generate_key()
    store = CustodyStore(tmp_path, key)
    seed(store)
    runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
    store = CustodyStore(tmp_path, key)
    with closing(store.connect()) as db:
        with pytest.raises(sqlite3.IntegrityError), db:
            db.execute('INSERT INTO wallet_bindings VALUES(?,?)', (OTHER, OTHER))
        with pytest.raises(sqlite3.IntegrityError), db:
            db.execute('UPDATE wallet_bindings SET account_key=? WHERE owner=?', (OTHER, ACTIVE))
        db.execute('DELETE FROM wallet_bindings WHERE owner=?', (ACTIVE,))
        db.commit()
        assert store.get(resolve_wallet_owner(USER))['material']['npub'] == 'fixture-a'
        with pytest.raises(ValueError, match='mismatch'):
            runner.check(store.path)
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON wallet_bindings BEGIN SELECT RAISE(ABORT,'fail'); END")
    with pytest.raises(StorageError, match='binding'):
        store.insert(OTHER, {'npub': 'another'}, 'active')
    assert store.get(OTHER) is None
    with pytest.raises(SchemaMismatch):
        CustodyStore(tmp_path, key)


def test_postgres_binding_rehearsal(tmp_path, monkeypatch):
    """Requires a separate empty database for this one-way migration test."""
    import os
    from sqlalchemy.engine import make_url
    from app import postgres_migrations as pg
    from app.database import postgres_engine
    from app.postgres_import import import_database, verify_database, ImportRefused

    admin = os.getenv('OAKGATE_BINDINGS_TEST_ADMIN_URL')
    runtime = os.getenv('OAKGATE_BINDINGS_TEST_URL')
    if not admin or not runtime:
        pytest.skip('Requires an empty disposable *_bindings_test database')
    target, role = make_url(admin), make_url(runtime)
    assert target.database.endswith('_bindings_test')
    assert role.database == target.database
    assert (role.host, role.port, role.query) == (target.host, target.port, target.query)
    pg.initialize(admin)  # Refuses nonempty databases.
    engine = postgres_engine(admin)
    try:
        name = engine.dialect.identifier_preparer.quote_identifier(role.username)
        with engine.begin() as db:
            db.exec_driver_sql('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            db.exec_driver_sql('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO ' + name)
            db.exec_driver_sql('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO ' + name)
        key = Fernet.generate_key()
        local = CustodyStore(tmp_path, key)
        ticket, payment = seed(local)
        path = local.path
        runner.upgrade(path, tmp_path / 'backup', bindings=True)
        with pytest.raises(ImportRefused, match='matching'):
            import_database(path, tmp_path / 'mismatch', admin, writers_stopped=True)
        assert not cutover_marker(path).exists()

        existing = CustodyStore(tmp_path, key, database_url=runtime)
        old_ticket, old_payment = seed(existing)
        before = snapshot(existing)
        existing.database.close()

        def interrupt(*args):
            raise RuntimeError('after backfill')

        with monkeypatch.context() as patch:
            patch.setattr(pg, 'verify_binding_grants', interrupt)
            with pytest.raises(RuntimeError, match='after backfill'):
                pg.upgrade_bindings(admin, role.username)
        with engine.connect() as db:
            assert pg.verify(db) == pg.REVISION
        assert pg.upgrade_bindings(admin, role.username) == 2
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            assert resolve_wallet_owner(store.principal(USER)) == ACTIVE
            assert resolve_wallet_owner(store.principal(dict(USER, sub='bob'))) == PENDING
            assert resolve_wallet_owner(store.principal(dict(USER, sub='carol'))) == OTHER
            assert compare_binding(store, USER) == 'active'
            assert compare_binding(store, dict(USER, sub='bob')) == 'pending'
            assert compare_binding(store, dict(USER, sub='carol')) == 'unconnected'
            assert_preserved(store, before, old_ticket, old_payment)
            assert compare_binding(store, dict(USER, sub='carol')) == 'pending'
            with pytest.raises(ValueError, match='Expected revision'):
                pg.upgrade_bindings(admin, role.username)
        finally:
            store.database.close()

        # Clear only the fixture rows just created in this initially empty test DB.
        with engine.begin() as db:
            for table in reversed(pg.with_bindings.sorted_tables):
                db.execute(table.delete())
        result = import_database(path, tmp_path / 'transfer', admin, writers_stopped=True)
        assert result['revision'] == wallet_bindings.REVISION
        assert result['tables']['wallet_bindings']['rows'] == 2
        assert verify_database(path, admin, writers_stopped=True)['tables'] == result['tables']
        imported = CustodyStore(tmp_path, key, database_url=runtime)
        try:
            assert bindings(imported) == {ACTIVE: ACTIVE, PENDING: PENDING}
            assert PaymentStore(imported).get(payment)['owner'] == ACTIVE
            assert RequestStore(imported).get(ACTIVE, ticket)['purpose'] == 'fixture'
        finally:
            imported.database.close()
    finally:
        engine.dispose()


@pytest.mark.parametrize('explicit', [False, True])
def test_session_survives_upgrade_and_new_wallet_setup_is_atomic(tmp_path, explicit):
    import asyncio
    from test_wallets import setup, form, login

    async def run():
        key = Fernet.generate_key()
        client, sessions, service, backend = setup(tmp_path)
        async with client:
            service.store = CustodyStore(tmp_path, key)
            owner = await login(client, sessions)
            service.store.insert(owner, {'npub': 'existing', 'relay': service.default_relay}, 'active')
            before = snapshot(service.store)
            runner.upgrade(service.store.path, tmp_path / 'backup', bindings=True)
            service.store = CustodyStore(tmp_path, key, explicit_bindings=explicit)
            page = await client.get('/account')
            assert '1,234' in page.text and before == snapshot(service.store)
            other = await login(client, sessions, issuer='https://different.example')
            page = await client.get('/account', params={'owner': owner})
            assert 'Connect my Acorn' in page.text and '1,234' not in page.text
            backend.down = True
            assert (await client.post('/account/acorn/create', data=form())).status_code == 503
            assert service.store.get(other)['status'] == 'pending'
            assert bindings(service.store) == {owner: owner, other: other}
            backend.down = False
            assert (await client.post('/account/acorn/retry', data=form())).status_code == 303
            assert bindings(service.store) == {owner: owner, other: other}
            assert service.store.get(other)['status'] == 'active' and backend.created == 1

    asyncio.run(run())


def test_binding_comparison_never_selects_a_wallet(tmp_path, caplog, monkeypatch):
    import asyncio
    from app import binding_comparison
    from app.auth import current_session
    from fastapi import Request
    from test_wallets import setup, login

    async def run():
        key = Fernet.generate_key()
        client, sessions, service, _ = setup(tmp_path)
        app = client._transport.app
        counts = app.state.binding_comparison.counts

        @app.get('/test-double-session')
        async def twice(request: Request):
            assert await current_session(request)
            assert await current_session(request)
            return True

        async with client:
            service.store = CustodyStore(tmp_path, key)
            owner = await login(client, sessions, sub='alice', issuer=USER['iss'])
            service.store.insert(owner, {'npub': 'existing', 'relay': service.default_relay}, 'active')
            assert (await client.get('/test-double-session')).status_code == 200
            assert not counts
            runner.upgrade(service.store.path, tmp_path / 'backup', bindings=True)
            service.store = CustodyStore(tmp_path, key)
            assert (await client.get('/test-double-session')).status_code == 200
            assert counts == {'active': 1}

            # Simulate a future unequal mapping only in this disposable SQLite fixture.
            with closing(sqlite3.connect(service.store.path)) as db, db:
                db.execute('PRAGMA ignore_check_constraints=ON')
                db.execute('UPDATE wallet_bindings SET account_key=?', (OTHER,))
            assert '1,234' in (await client.get('/account')).text
            assert counts['missing'] == 1
            assert await login(client, sessions, sub='carol', issuer=USER['iss']) == OTHER
            page = await client.get('/account')
            assert 'Connect my Acorn' in page.text and '1,234' not in page.text
            assert counts['mismatch'] == 1
            assert bindings(service.store) == {OTHER: ACTIVE}

            def fail(*args):
                raise RuntimeError('sensitive fixture ' + ACTIVE)

            monkeypatch.setattr(binding_comparison, 'compare_binding', fail)
            await login(client, sessions, sub='alice', issuer=USER['iss'])
            assert '1,234' in (await client.get('/account')).text
            assert counts['error'] == 1
            assert 'missing=1 mismatch=1 orphan=0 error=1' in caplog.text
            for value in (ACTIVE, OTHER, USER['iss'], 'alice', 'carol', 'sensitive fixture'):
                assert value not in caplog.text

    asyncio.run(run())


def test_binding_comparison_states(tmp_path):
    key = Fernet.generate_key()
    store = CustodyStore(tmp_path, key)
    seed(store)
    runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
    store = CustodyStore(tmp_path, key)
    assert compare_binding(store, USER) == 'active'
    assert compare_binding(store, dict(USER, sub='bob')) == 'pending'
    assert compare_binding(store, dict(USER, sub='carol')) == 'unconnected'
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute('INSERT INTO wallet_bindings VALUES (?,?)', (OTHER, OTHER))
    assert compare_binding(store, dict(USER, sub='carol')) == 'orphan'


def test_resolution_requires_opt_in_and_verified_coverage(tmp_path, monkeypatch):
    from app.wallets import configured_service
    from app.db_diagnostics import SchemaValidationError

    key = Fernet.generate_key()
    monkeypatch.setenv('OAKGATE_CUSTODY_KEY', key.decode())
    monkeypatch.setenv('OAKGATE_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('OAKGATE_DATABASE_URL', raising=False)
    monkeypatch.delenv('OAKGATE_WALLET_RESOLUTION', raising=False)
    store = configured_service().store
    assert not store.explicit_bindings
    seed(store)
    monkeypatch.setenv('OAKGATE_WALLET_RESOLUTION', 'typo')
    with pytest.raises(ValueError, match='OAKGATE_WALLET_RESOLUTION'):
        configured_service()
    monkeypatch.setenv('OAKGATE_WALLET_RESOLUTION', 'explicit')
    with pytest.raises(StorageError, match='0002'):
        configured_service()
    runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
    before = snapshot(store)
    for _ in range(2):
        restarted = configured_service().store
        assert restarted.explicit_bindings
        assert resolve_wallet_owner(restarted.principal(dict(USER, owner=OTHER))) == ACTIVE
        assert snapshot(restarted) == before
    with closing(restarted.connect()) as db, db:
        db.execute('DELETE FROM wallet_bindings WHERE owner=?', (PENDING,))
    with pytest.raises(SchemaValidationError):
        configured_service()
    assert bindings(restarted) == {ACTIVE: ACTIVE}


@pytest.mark.parametrize('fault', ['missing', 'unequal', 'unavailable'])
def test_explicit_resolution_denies_drift_without_replacing_wallet(tmp_path, monkeypatch, fault):
    import asyncio
    from unittest.mock import AsyncMock
    from test_wallets import setup, login, form

    async def run():
        client, sessions, service, backend = setup(tmp_path)
        key = Fernet.generate_key()
        store = CustodyStore(tmp_path, key)
        async with client:
            owner = await login(client, sessions, sub='alice', issuer=USER['iss'])
            store.insert(owner, {'npub': 'existing', 'relay': service.default_relay}, 'active')
            runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
            service.store = CustodyStore(tmp_path, key, explicit_bindings=True)
            assert '1,234' in (await client.get('/account')).text
            before = snapshot(service.store)
            with closing(service.store.connect()) as db, db:
                if fault == 'missing':
                    db.execute('DELETE FROM wallet_bindings')
                elif fault == 'unequal':
                    db.execute('PRAGMA ignore_check_constraints=ON')
                    db.execute('UPDATE wallet_bindings SET account_key=?', (OTHER,))
                else:
                    db.execute('ALTER TABLE wallet_bindings RENAME TO unavailable')
            page = await client.get('/account')
            assert page.status_code == 503 and owner not in page.text
            assert '1,234' not in page.text and 'Connect my Acorn' not in page.text
            assert (await client.post('/account/acorn/create', data=form())).status_code == 503
            assert (await client.post('/account/send', data=form())).status_code == 503
            assert (await client.get('/account/recovery')).status_code == 503
            if fault == 'unequal':
                await login(client, sessions, sub='carol', issuer=USER['iss'])
                assert (await client.get('/account')).status_code == 503
            assert snapshot(service.store) == before and backend.created == 0
            assert (await client.get('/api/me')).status_code == 200
            monkeypatch.setattr(client._transport.app.state.provider, 'metadata',
                                AsyncMock(side_effect=ValueError()))
            assert (await client.post('/auth/logout', data=form())).status_code == 200
            assert (await client.get('/api/me')).status_code == 401

    asyncio.run(run())


def test_request_uses_resolved_owner_without_persisting_it(tmp_path, monkeypatch):
    import asyncio
    from test_wallets import setup, login

    async def run():
        client, sessions, service, _ = setup(tmp_path)
        key = Fernet.generate_key()
        store = CustodyStore(tmp_path, key)
        store.insert(ACTIVE, {'npub': 'fixture', 'relay': service.default_relay}, 'active')
        runner.upgrade(store.path, tmp_path / 'backup', bindings=True)
        service.store = CustodyStore(tmp_path, key, explicit_bindings=True)
        async with client:
            await login(client, sessions, sub='carol', issuer=USER['iss'])
            # Simulate only the future lookup result. Production rejects unequal rows.
            with monkeypatch.context() as patch:
                patch.setattr('app.custody.binding_owner', lambda db, account: ACTIVE)
                assert '1,234' in (await client.get('/account')).text
            assert ACTIVE not in (await client.get('/api/me')).text
            assert 'Connect my Acorn' in (await client.get('/account')).text
            assert bindings(service.store) == {ACTIVE: ACTIVE}

    asyncio.run(run())
