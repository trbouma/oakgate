"""Quiesced joint restore using two private clusters and synthetic wallet material."""
import asyncio
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import subprocess

from cryptography.fernet import Fernet, InvalidToken
import pytest
from sqlalchemy import inspect

from acorn.outbox import TransferJournal
from app.custody import Busy, CustodyStore
from app.gift_provisioning import GiftProvisioner
from app.gift_reservations import FundingWriter
from app.gift_settlement import advance_funding, reconcile_funding
from app.gift_storage import load_approval
from app.wallets import WalletService
from trials.test_gift_settlement import AmbiguousSwapError, RELAY, balances, lab
from trials.test_postgres_funding import batch, cluster, isolated_cluster


def archive(engine, *, restore=None):
    # Never inherit a connection to an operator's database.
    target = engine.url
    socket = Path(target.query['host'])
    assert socket.parent == Path('/tmp') and socket.name.startswith('og-')
    assert target.database == 'isolated_gift_test' and target.username == 'migrator'
    command = (['pg_dump', '--format=custom', '--compress=0'] if restore is None else
               ['pg_restore', '--exit-on-error', '--single-transaction'])
    return subprocess.run(command + ['--host', str(socket), '--username', target.username,
                                     '--dbname', target.database, '--no-password'],
                          check=True, input=restore, stdout=subprocess.PIPE,
                          env={k: v for k, v in os.environ.items() if not k.startswith('PG')}).stdout


def fingerprint(engine):
    with engine.connect() as db:
        names = inspect(db).get_table_names(schema='public')
        quote = engine.dialect.identifier_preparer.quote
        result = {}
        for name in names:
            rows = db.exec_driver_sql(
                f'SELECT to_jsonb(t)::text FROM public.{quote(name)} t ORDER BY 1').scalars()
            result[name] = sha256('\n'.join(rows).encode()).digest()
        result['sequence'] = tuple(db.exec_driver_sql(
            'SELECT last_value,is_called FROM public.pos_audit_id_seq').one())
        return result


def copy_journal(source, destination):
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src, \
            closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)
        assert dst.execute('PRAGMA integrity_check').fetchall() == [('ok',)]


@pytest.mark.parametrize('index', [0, 2], ids=['lost-cash', 'lost-final-clear'])
def test_joint_restore(batch, cluster, lab, tmp_path, index):
    service, writer, account, other, approval = batch
    wallets, mints, journal = lab
    source = cluster[-1]
    legs = approval.funding.legs
    interrupted = legs[index]
    assert (interrupted.quote.unit == 'sat') == (index == 0)
    operation = interrupted.operation
    before = fingerprint(source)
    stale = tmp_path / 'older-journal'

    async def interrupt():
        for i, leg in enumerate(legs[:index + 1]):
            mints[leg.quote.mint].interrupt = i == index
            if i == index:
                copy_journal(journal.path, stale)
            await advance_funding(service, account, approval, verified_generation=1,
                                  journal=journal(), writer=writer, recover_only=False)

    with pytest.raises(AmbiguousSwapError):
        asyncio.run(interrupt())
    assert journal().status(wallets.open('giver'), operation)['state'] == 'swapping'
    counts = {name: mint.count for name, mint in mints.items()}
    assert counts[interrupted.quote.mint] == 1

    # No active worker or open application connection during either backup.
    writer.close()
    service.store.database.close()
    saved = fingerprint(source)
    source.dispose()
    backup_key = Fernet.generate_key()
    dump = tmp_path / 'synthetic.dump.enc'
    dump.write_bytes(Fernet(backup_key).encrypt(archive(source)))
    snapshot = tmp_path / 'journal-snapshot'
    copy_journal(journal.path, snapshot)
    files = (dump, snapshot)
    digests = [sha256(f.read_bytes()).digest() for f in files]
    journal.path.rename(tmp_path / 'offline-original')
    source.dispose()

    with isolated_cluster() as (_, runtime, funding, restored):
        assert restored.url.query['host'] != source.url.query['host']
        assert digests == [sha256(f.read_bytes()).digest() for f in files]
        archive(restored, restore=Fernet(backup_key).decrypt(dump.read_bytes()))
        assert fingerprint(restored) == saved
        active = tmp_path / 'restored-journal'
        copy_journal(snapshot, active)
        with pytest.raises(InvalidToken):
            TransferJournal(active, Fernet.generate_key())

        store = CustodyStore(tmp_path, os.environ['OAKGATE_CUSTODY_KEY'], database_url=runtime,
                             explicit_bindings=True, sync_handles=False)
        with closing(store.database), closing(FundingWriter(store, funding)) as worker:
            recovered = GiftProvisioner(WalletService(store, wallets, default_relay=RELAY), [])
            assert load_approval(recovered, account, approval.funding.provision_id) == approval

            def reconcile(path):
                return asyncio.run(reconcile_funding(recovered, operation, writer=worker,
                                    journal=TransferJournal(path, journal.key)))

            with pytest.raises(ValueError, match='journal mismatch'):
                reconcile(stale)
            with pytest.raises(Busy):
                store.acquire(account)
            store.release(other, store.acquire(other))
            assert fingerprint(restored) == saved
            assert counts == {name: mint.count for name, mint in mints.items()}
            assert reconcile(active) == 'confirmed'
            once = fingerprint(restored)
            assert reconcile(active) == 'confirmed'
            store.release(account, store.acquire(account))
            assert fingerprint(restored) == once
            assert {k for k in before if once[k] != before[k]} == {'gift_transfers'}
            assert {name: mint.count - counts[name] for name, mint in mints.items()} == {
                name: int(name == interrupted.quote.mint) for name in mints}
            with closing(store.connect()) as db:
                for i, leg in enumerate(legs):
                    row = db.execute('SELECT state,event_id FROM gift_transfers WHERE operation_id=?',
                                     (leg.operation,)).fetchone()
                    progress = approval.funding.progress(TransferJournal(active, journal.key),
                                                         wallets.open('giver'), leg)
                    if i <= index:
                        assert row['state'] == progress['state'] == 'confirmed'
                        assert row['event_id'] and row['event_id'] == progress['event_id']
                    else:
                        assert row['state'] == 'approved' and progress is None
                assert db.execute('SELECT activated_at FROM gift_lifecycle').fetchone()[0] is None
            expected = {(leg.quote.mint, leg.quote.unit): leg.quote.recipient_amount
                        for leg in legs[:index + 1]}
            assert asyncio.run(balances(wallets, 'gift')) == expected
            assert asyncio.run(balances(wallets, 'giver')) == {
                (leg.quote.mint, leg.quote.unit): (leg.quote.residual if i <= index else leg.quote.balance)
                for i, leg in enumerate(legs)}

    # The restored client must not write back to either the source or its backups.
    assert fingerprint(source) == saved
    assert not journal.path.exists()
    assert digests == [sha256(f.read_bytes()).digest() for f in files]
