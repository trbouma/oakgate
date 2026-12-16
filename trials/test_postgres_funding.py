"""Disposable PostgreSQL only. No ambient DSNs, TCP listeners or external wallets."""
import asyncio
from contextlib import closing, contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.engine import URL

from app import postgres_migrations as pg
from app.custody import Busy, CustodyStore
from app.database import StorageError, postgres_engine
from app.gift_provisioning import GiftProvisioner
from app.gift_reservations import FundingWriter
from app.gift_settlement import advance_funding, pending_funding, reconcile_funding
from app.postgres_import import import_database
from app.wallets import WalletService
from trials.test_gift_settlement import (AmbiguousSwapError, CASH, RED, BLUE, RELAY,
                                         approved_batch, balances, lab)


@contextmanager
def isolated_cluster():
    if not all(shutil.which(name) for name in ('initdb', 'pg_ctl', 'psql')):
        pytest.skip('Requires local PostgreSQL tools')
    with tempfile.TemporaryDirectory(prefix='og-', dir='/tmp') as root:
        env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
        data = str(Path(root) / 'data')
        def run(*args):
            subprocess.run(args, check=True, env=env, stdout=subprocess.DEVNULL)
        run('initdb', '-D', data, '-U', 'bootstrap', '--auth-local=trust', '--auth-host=reject',
            '--encoding=UTF8', '--locale=C')
        run('pg_ctl', '-D', data, '-l', root + '/log', '-o',
            f"-c listen_addresses='' -c unix_socket_directories={root}", '-w', 'start')
        try:
            def sql(statement, database='postgres'):
                run('psql', '-X', '-h', root, '-U', 'bootstrap', '-d', database,
                    '-v', 'ON_ERROR_STOP=1', '-c', statement)
            sql('CREATE ROLE migrator LOGIN; CREATE ROLE runtime LOGIN; CREATE ROLE funding LOGIN')
            sql('CREATE DATABASE isolated_gift_test OWNER migrator')
            sql('REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT CREATE ON SCHEMA public TO migrator',
                'isolated_gift_test')
            def url(user):
                return URL.create('postgresql+psycopg', username=user, database='isolated_gift_test',
                                  query={'host': root}).render_as_string(hide_password=False)
            admin = url('migrator')
            engine = postgres_engine(admin)
            try:
                with engine.connect() as db:
                    assert db.exec_driver_sql('SHOW listen_addresses').scalar_one() == ''
                    if os.getenv('OAKGATE_TRIAL_PG_MAJOR'):
                        version = int(db.exec_driver_sql('SHOW server_version_num').scalar_one())
                        assert version // 10000 == int(os.environ['OAKGATE_TRIAL_PG_MAJOR'])
                yield admin, url('runtime'), url('funding'), engine
            finally:
                engine.dispose()
        finally:
            run('pg_ctl', '-D', data, '-m', 'fast', '-w', 'stop')


@pytest.fixture
def cluster():
    with isolated_cluster() as target:
        admin, _, _, engine = target
        pg.initialize(admin)
        with engine.begin() as db:
            db.exec_driver_sql('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO runtime')
            db.exec_driver_sql('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO runtime')
        for step in (pg.upgrade_bindings, pg.upgrade_bearer, pg.upgrade_provisioning, pg.upgrade_gifts):
            step(admin, 'runtime')
        with engine.begin() as db:
            db.exec_driver_sql("""GRANT SELECT ON alembic_version,wallets,wallet_bindings,
                outgoing_payments,bearer_wallets,bearer_provisions,gift_lifecycle,gift_transfers TO funding""")
            db.exec_driver_sql("""GRANT UPDATE (state,event_id,encrypted_evidence,
                lease,lease_until,next_attempt) ON gift_transfers TO funding""")
        yield target


@pytest.fixture
def batch(cluster, lab, tmp_path, monkeypatch):
    admin, runtime, funding, engine = cluster
    wallets, mints, journal = lab
    key = Fernet.generate_key()
    monkeypatch.setenv('OAKGATE_CUSTODY_KEY', key.decode())
    reopen, account, approval = asyncio.run(approved_batch(lab, tmp_path, (CASH, RED, BLUE), key=key))
    source = reopen()
    other = 'b' * 64
    source.store.insert(other, wallets.material['holder'], 'active')
    import_database(source.store.path, tmp_path / 'snapshot', admin, writers_stopped=True)
    store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
    service = GiftProvisioner(WalletService(store, wallets, default_relay=RELAY), [])
    service.limits = source.limits
    writer = FundingWriter(store, funding)
    try:
        yield service, writer, account, other, approval
    finally:
        writer.close()
        store.database.close()


def test_recover_mixed_postgres(batch, cluster, lab):
    service, writer, account, other, approval = batch
    wallets, mints, journal = lab
    admin, runtime, funding, engine = cluster
    store = service.store
    for url in (admin, runtime):
        with pytest.raises(StorageError):
            FundingWriter(store, url)
    def snapshot():
        with closing(store.connect()) as db:
            return [tuple(r[i] for i in range(6)) for r in db.execute('SELECT * FROM wallets ORDER BY owner')]
    before = snapshot()

    async def run():
        for i, leg in enumerate(approval.funding.legs):
            mint = mints[leg.quote.mint]
            mint.interrupt = True
            with pytest.raises(AmbiguousSwapError):
                await advance_funding(service, account, approval, verified_generation=1,
                                      journal=journal(), writer=writer, recover_only=False)
            assert mint.count == 1
            with pytest.raises(Busy):
                store.acquire(account)
            store.release(other, store.acquire(other))
            with engine.begin() as db:
                db.exec_driver_sql("UPDATE gift_transfers SET next_attempt=1 WHERE state='held'")
            assert [r['operation_id'] for r in pending_funding(service)] == [leg.operation]
            restarted = FundingWriter(store, funding)
            try:
                for _ in range(2):
                    assert await reconcile_funding(service, leg.operation, journal=journal(),
                                                   writer=restarted) == 'confirmed'
            finally:
                restarted.close()
            assert not pending_funding(service)
            assert mint.count == 2
            store.release(account, store.acquire(account))
        assert await balances(wallets, 'gift') == {CASH: 5, RED: 8, BLUE: 8}

    asyncio.run(run())
    assert snapshot() == before
    with engine.connect() as db:
        assert db.exec_driver_sql("SELECT count(*) FROM gift_lifecycle WHERE activated_at IS NOT NULL").scalar() == 0
        assert not db.exec_driver_sql("SELECT has_any_column_privilege('runtime','gift_transfers','UPDATE')").scalar()


def test_competing_workers_and_stale_dispatch(batch, cluster, lab):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.gift_settlement import _reserve, _dispatch_guard

    service, writer, account, other, approval = batch
    _, mints, journal = lab
    _, _, funding, engine = cluster
    store = service.store
    operation = approval.funding.legs[0].operation

    def reserve():
        return _reserve(service, account, approval, 1, journal(), False, writer, None)

    lease = store.acquire(account)
    with pytest.raises(Busy):
        reserve()
    store.release(account, lease)
    barrier = Barrier(2)

    def compete(_):
        barrier.wait(timeout=5)
        try:
            return reserve()
        except Busy:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        winners = [r for r in workers.map(compete, range(2)) if r]
    assert len(winners) == 1
    sender, receiver, leg, token, fresh = winners[0]
    assert fresh
    guard = _dispatch_guard(service, writer, operation, token)
    with pytest.raises(Busy):
        guard(approval.funding.legs[1].operation)
    with pytest.raises(Busy):
        asyncio.run(reconcile_funding(service, operation, journal=journal(), writer=writer))
    with engine.begin() as db:
        db.exec_driver_sql("UPDATE gift_transfers SET lease_until=1 WHERE state='started'")
    assert asyncio.run(reconcile_funding(service, operation, journal=journal(), writer=writer)) == 'unsubmitted'
    store.release(account, store.acquire(account))
    with pytest.raises(Busy):
        asyncio.run(approval.funding.submit(journal(), sender, receiver, leg, before_reserve=guard))
    assert approval.funding.progress(journal(), sender, leg) is None
    with pytest.raises(ValueError, match='No attempted'):
        asyncio.run(reconcile_funding(service, operation, journal=journal(), writer=writer))
    assert all(m.count == 0 for m in mints.values())
    with engine.begin() as db:
        db.exec_driver_sql('GRANT UPDATE (net) ON gift_transfers TO funding')
    with pytest.raises(StorageError, match='grants'):
        FundingWriter(store, funding)


def test_preflight_failure_and_missing_journal(batch, cluster, lab, tmp_path, monkeypatch):
    from acorn.outbox import TransferJournal
    from app.gift_funding import GiftFunding
    from unittest.mock import AsyncMock

    service, writer, account, other, approval = batch
    wallets, mints, journal = lab
    store = service.store
    operation = approval.funding.legs[0].operation

    async def run():
        async def attempt():
            await advance_funding(service, account, approval, verified_generation=1,
                                  journal=journal(), writer=writer, recover_only=False)
        with monkeypatch.context() as patch:
            patch.setattr(GiftFunding, 'submit', AsyncMock(side_effect=ValueError('quote expired')))
            with pytest.raises(ValueError, match='quote expired'):
                await attempt()
        store.release(account, store.acquire(account))
        assert not pending_funding(service)
        mints[CASH[0]].interrupt = True
        with pytest.raises(AmbiguousSwapError):
            await attempt()
        empty = TransferJournal(tmp_path / 'wrong', Fernet.generate_key(), create=True)
        with pytest.raises(ValueError, match='journal mismatch'):
            await reconcile_funding(service, operation, journal=empty, writer=writer)
        with pytest.raises(Busy):
            store.acquire(account)
        store.release(other, store.acquire(other))
        service.limits.clear()
        assert await reconcile_funding(service, operation, journal=journal(), writer=writer) == 'confirmed'
        assert await balances(wallets, 'gift') == {CASH: 5}
        with pytest.raises(ValueError, match='unavailable'):
            await attempt()
        assert mints[CASH[0]].count == 2
        store.release(account, store.acquire(account))

    asyncio.run(run())


def test_operator_recovery_only(batch, cluster, lab, monkeypatch, capsys):
    import json
    from app import gift_recovery
    service, writer, account, other, approval = batch
    wallets, mints, journal = lab
    _, runtime, funding, engine = cluster
    operation = approval.funding.legs[0].operation
    for name, value in dict(DATABASE_URL=runtime, WALLET_RESOLUTION='explicit',
                            GIFT_WORKER_URL=funding, GIFT_JOURNAL=str(journal.path),
                            GIFT_JOURNAL_KEY=journal.key.decode(), BOOTSTRAP_RELAY=RELAY,
                            ALLOWED_RELAYS=RELAY, BOOTSTRAP_MINT=CASH[0]).items():
        monkeypatch.setenv('OAKGATE_' + name, value)
    monkeypatch.setattr('app.wallets.AcornBackend', lambda mint: wallets)
    with pytest.raises(SystemExit) as fail:
        gift_recovery.main(['reconcile', operation])
    assert fail.value.code == 1
    assert not any(m.count for m in mints.values())
    mints[CASH[0]].interrupt = True
    with pytest.raises(AmbiguousSwapError):
        asyncio.run(advance_funding(service, account, approval, verified_generation=1,
                                    journal=journal(), writer=writer, recover_only=False))
    with engine.begin() as db:
        db.exec_driver_sql("UPDATE gift_transfers SET next_attempt=1 WHERE state='held'")
    capsys.readouterr()
    gift_recovery.main(['pending'])
    assert [r['operation_id'] for r in json.loads(capsys.readouterr().out)] == [operation]
    gift_recovery.main(['reconcile', operation])
    assert json.loads(capsys.readouterr().out) == 'confirmed'
    assert mints[CASH[0]].count == 2 and mints[RED[0]].count == 0


def test_existing_approval_blocks_timed_upgrade(batch, cluster):
    from app.db_diagnostics import SchemaValidationError
    from app.migrations import gifts
    admin, _, _, engine = cluster
    with engine.connect() as db:
        before = db.exec_driver_sql("SELECT * FROM gift_lifecycle").all()
    assert before
    with pytest.raises(SchemaValidationError, match="policy review"):
        pg.upgrade_timed_gifts(admin, 'runtime')
    with engine.connect() as db:
        assert pg.verify(db) == gifts.REVISION
        assert db.exec_driver_sql("SELECT * FROM gift_lifecycle").all() == before
