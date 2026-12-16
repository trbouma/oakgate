"""Offline 0005 migration, rollback, isolation and least privilege."""
import asyncio
from contextlib import closing
import os
import sqlite3

from cryptography.fernet import Fernet
import pytest
from sqlalchemy.engine import make_url

from app import db_migrations as runner, postgres_migrations as pg
from app.custody import CustodyStore
from app.database import StorageError, postgres_engine
from app.migrations import gifts, provisioning
from app.migrations.baseline import SchemaMismatch
from test_gift_provisioning import (CASH, RED, enable, exercise, fake_backend,
                                    fixture_relay, seed, sqlite_store)


def inventory(store):
    with closing(store.connect()) as db:
        return {name: [tuple(row[i] for i in range(len(table.columns))) for row in
                       db.execute(f'SELECT * FROM "{name}" ORDER BY 1')]
                for name, table in provisioning.schema.tables.items()}


def prepared(tmp_path, monkeypatch):
    enable(monkeypatch)
    key = Fernet.generate_key()
    store = sqlite_store(tmp_path, key)
    asyncio.run(exercise(store, [CASH, RED], fake_backend()))
    assert not store.database.has_gift_storage
    return key, store


def test_sqlite_upgrade_preserves_all_tables_and_backup(tmp_path, monkeypatch):
    key, store = prepared(tmp_path, monkeypatch)
    before = inventory(store)
    backup = tmp_path / 'before-gifts'
    assert runner.upgrade(store.path, backup, gift_storage=True)['revision'] == gifts.REVISION
    assert runner.check(backup)['revision'] == provisioning.REVISION
    after = CustodyStore(tmp_path, key, explicit_bindings=True)
    assert after.database.has_gift_storage and after.database.has_provisioning
    assert inventory(after) == before
    assert runner.check(store.path, preflight=True)['bearer_wallets'] == 1
    with closing(after.connect()) as db:
        for table in gifts.TABLES:
            assert db.execute('SELECT count(*) FROM ' + table.name).fetchone()[0] == 0
    with pytest.raises(SchemaMismatch):
        runner.upgrade(store.path, tmp_path / 'again', gift_storage=True)
    with closing(after.connect()) as db:
        db.execute('DROP INDEX gift_deadlines')
    with pytest.raises(SchemaMismatch):
        runner.check(store.path)


def test_sqlite_interrupted_upgrade(tmp_path, monkeypatch):
    _, store = prepared(tmp_path, monkeypatch)
    before = inventory(store)
    def interrupt(conn):
        gifts.gifts.create(conn)
        raise RuntimeError('interrupted')
    monkeypatch.setattr(gifts, 'upgrade_verified', interrupt)
    with pytest.raises(RuntimeError, match='interrupted'):
        runner.upgrade(store.path, tmp_path / 'backup', gift_storage=True)
    assert runner.check(store.path)['revision'] == provisioning.REVISION
    assert inventory(store) == before


def test_storage_constraints(tmp_path, monkeypatch):
    key, store = prepared(tmp_path, monkeypatch)
    runner.upgrade(store.path, tmp_path / 'backup', gift_storage=True)
    upgraded = CustodyStore(tmp_path, key, explicit_bindings=True)
    with closing(upgraded.connect()) as db, db:
        ident, origin = db.execute("""SELECT p.id,w.wallet_id FROM bearer_provisions p
            JOIN wallets w ON w.owner=p.funder""").fetchone()
        db.execute("""INSERT INTO gift_lifecycle(provision,origin_wallet,encrypted_approval,
                   generation,approved_at,return_days) VALUES(?,?,?,1,10,7)""", (ident, origin, b'sealed'))
        for change in ('activated_at=20', 'deadline=20', 'retired_at=22', "disposition='return'",
                       'accepted_at=10', 'generation=1.5'):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute('UPDATE gift_lifecycle SET ' + change)
        db.execute('UPDATE gift_lifecycle SET activated_at=20,deadline=604820')
        db.execute("INSERT INTO gift_reservations VALUES('a',?,21,NULL,NULL,?)", (ident, b'intent'))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO gift_reservations VALUES('b',?,22,NULL,NULL,?)", (ident, b'intent'))
        db.execute("UPDATE gift_reservations SET resolved_at=23,outcome='failed'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("""UPDATE gift_lifecycle SET disposition='return',
                          destination_wallet=origin_wallet,revoked_at=604819""")
        db.execute("""UPDATE gift_lifecycle SET disposition='return',
                      destination_wallet=origin_wallet,revoked_at=604820""")
        db.execute("""INSERT INTO gift_transfers(operation_id,provision,purpose,asset,input_keyset,
                   net,fee,fee_limit,encrypted_intent,state) VALUES('ref',?,'return','cash:sat','key',
                   5,2,2,?,'approved')""", (ident, b'intent'))
        for change in ("state='confirmed'", "state='submitted'", 'fee=3', 'net=0', "lease='missing'"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute('UPDATE gift_transfers SET ' + change)
        db.execute("UPDATE gift_transfers SET state='confirmed',event_id='event',encrypted_evidence=?",
                   (b'evidence',))


def test_postgres_gift_migration(tmp_path, monkeypatch):
    admin = os.getenv('OAKGATE_GIFT_TEST_ADMIN_URL')
    runtime = os.getenv('OAKGATE_GIFT_TEST_URL')
    if not admin or not runtime:
        pytest.skip('Requires an empty disposable *_gift_test PostgreSQL database')
    target, role = make_url(admin), make_url(runtime)
    assert target.database.endswith('_gift_test')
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
        pg.upgrade_provisioning(admin, role.username)
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            seed(store)
            fixture_relay(store)
            asyncio.run(exercise(store, [CASH, RED], fake_backend()))
            before = inventory(store)
        finally:
            store.database.close()
        with monkeypatch.context() as patch:
            original = pg.verify_bearer_grants
            def stop(*args):
                raise RuntimeError('after grants')
            patch.setattr(pg, 'verify_bearer_grants', lambda conn, user, tables: stop()
                          if tables == gifts.TABLES else original(conn, user, tables))
            with pytest.raises(RuntimeError, match='after grants'):
                pg.upgrade_gifts(admin, role.username)
        with engine.connect() as db:
            assert pg.verify(db) == provisioning.REVISION
        assert pg.upgrade_gifts(admin, role.username) == {'personal': 2, 'bearer': 1}
        store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
        try:
            assert store.database.has_gift_storage
            assert inventory(store) == before
            with closing(store.connect()) as db:
                for table in gifts.TABLES:
                    assert db.execute('SELECT count(*) FROM ' + table.name).fetchone()[0] == 0
        finally:
            store.database.close()
        # Two independent sessions must not reserve the same gift simultaneously.
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from sqlalchemy.exc import IntegrityError
        with engine.begin() as db:
            ident, origin = db.exec_driver_sql("""SELECT p.id,w.wallet_id FROM bearer_provisions p
                JOIN wallets w ON w.owner=p.funder""").one()
            db.execute(gifts.gifts.insert().values(
                provision=ident, origin_wallet=origin, generation=1, approved_at=10,
                activated_at=20, return_days=0, encrypted_approval=b'synthetic'))
        ready = Barrier(2)

        def reserve(payment):
            try:
                with engine.begin() as db:
                    ready.wait(timeout=10)
                    db.execute(gifts.reservations.insert().values(
                        provision=ident, payment_id=payment, reserved_at=21, encrypted_intent=b'test'))
                return True
            except IntegrityError as error:
                assert error.orig.sqlstate == '23505'
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(reserve, ['first', 'second'])) == [False, True]
        with engine.begin() as db:
            db.exec_driver_sql('GRANT UPDATE (state) ON gift_transfers TO ' + name)
        with pytest.raises(StorageError):
            CustodyStore(tmp_path, key, database_url=runtime)
    finally:
        engine.dispose()


def test_approval_reopens_without_requote(tmp_path, monkeypatch):
    from dataclasses import replace
    from acorn.funding import FundingQuote
    from app.gift_funding import FundingLeg, GiftFunding, funding_reference
    from app.gift_provisioning import configured_provisioner, asset_key
    from app.gift_storage import Approval, load_approval, save_approval
    from app.wallets import DEFAULT_RELAY, WalletService
    from test_wallet_bindings import ACTIVE, OTHER

    key, old = prepared(tmp_path, monkeypatch)
    runner.upgrade(old.path, tmp_path / 'before', gift_storage=True)
    backend = fake_backend()
    backend.mint = 'https://cash.invalid'
    backend.public_identity = lambda material: dict(hex=material['npub'], npub=material['npub'])

    def reopen():
        store = CustodyStore(tmp_path, key, explicit_bindings=True)
        return configured_provisioner(WalletService(store, backend))

    service = reopen()
    before = inventory(service.store)
    with closing(service.store.connect()) as db:
        ident, now = db.execute('SELECT id,initialized_at FROM bearer_provisions').fetchone()

    def leg(item, fee):
        quote = FundingQuote(mint=item.get('mint', backend.mint), unit=item.get('unit', 'sat'),
                             input_keyset='key', output_keyset='key', input_fee_ppk=fee*1000,
                             output_fee_ppk=0, balance=512, input_count=1, selected_amount=128,
                             recipient_amount=item['amount'], sender_fee=fee, receiver_fee=0,
                             max_fee=fee, _snapshot='private-snapshot')
        return FundingLeg(funding_reference(ident, asset_key(item)), quote)

    cash, red = leg(CASH, 1), leg(RED, 0)
    plan = GiftFunding(ident, 'fixture-a', 'npub-test', DEFAULT_RELAY, (cash, red))
    approval = Approval(plan, 1, 30, now)
    with pytest.raises(ValueError):
        save_approval(service, OTHER, approval)
    with pytest.raises(ValueError):
        save_approval(service, ACTIVE, replace(approval, funding=replace(plan, legs=(cash, cash))))
    save_approval(service, ACTIVE, approval)
    with pytest.raises(ValueError, match='fixed gift term'):
        save_approval(service, ACTIVE, replace(approval, return_days=0))
    assert load_approval(reopen(), ACTIVE, ident) == approval
    assert inventory(service.store) == before
    with pytest.raises(ValueError):
        load_approval(reopen(), OTHER, ident)
    with closing(service.store.connect()) as db, db:
        rows = list(db.execute('SELECT encrypted_intent FROM gift_transfers'))
        assert len(rows) == 2 and all(b'private-snapshot' not in row[0] for row in rows)
        db.execute("UPDATE gift_transfers SET net=1 WHERE asset='cash:sat'")
    with pytest.raises(ValueError, match='Inconsistent funding'):
        load_approval(reopen(), ACTIVE, ident)
