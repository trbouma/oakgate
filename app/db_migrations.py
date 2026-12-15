"""Explicit, offline maintenance adoption of OakGate's SQLite schema."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.exc import SQLAlchemyError

from app.database import StorageError, refuse_sqlite_cutover
from app.migrations import bearer, gifts, provisioning, wallet_bindings
from app.migrations.baseline import REVISION, SchemaMismatch
from app.migrations.sqlite_schema import validate, version


def open_existing(path, mode='ro'):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError('Database must be an existing file')
    return sqlite3.connect(path.as_uri() + '?mode=' + mode, uri=True,
                           timeout=5, isolation_level=None)


def check(path, *, preflight=False):
    with closing(open_existing(path)) as db:
        db.execute('BEGIN')
        missing = validate(db)
        revision = version(db)
        result = {'revision': revision, 'baseline': REVISION,
                  'missing_objects': [x['name'] for x in missing]}
        if revision in (bearer.REVISION, provisioning.REVISION, gifts.REVISION):
            counts = bearer.check_storage(db.execute)
            result.update(bindings=counts['personal'], bearer_wallets=counts['bearer'])
            if preflight:
                result['wallets'] = wallet_bindings.validate_owners(db.execute(
                    'SELECT w.owner,w.status FROM wallets w JOIN wallet_bindings b ON w.owner=b.owner'))
        elif preflight:
            result['wallets'] = wallet_bindings.validate_owners(db.execute('SELECT owner,status FROM wallets'))
        if revision == wallet_bindings.REVISION:
            result['bindings'] = wallet_bindings.check_coverage(db.execute)
        return result


def backup_database(path, backup):
    backup = Path(backup).absolute()
    # Exclusive creation prevents overwriting either the source or an old backup.
    fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(open_existing(path)) as source, closing(sqlite3.connect(backup)) as target:
        source.backup(target)
        if list(target.execute('PRAGMA integrity_check')) != [('ok',)]:
            raise SchemaMismatch('Backup integrity check failed; no migration performed')
    return str(backup)


def upgrade(path, backup, *, bindings=False, bearer_storage=False, provisions=False, gift_storage=False):
    refuse_sqlite_cutover(path)
    # BEGIN IMMEDIATE serializes the whole validation/backup/DDL/version operation.
    # All app/worker writers must also be stopped before maintenance.
    engine = create_engine('sqlite://', creator=lambda: open_existing(path, 'rw'), poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql('PRAGMA foreign_keys=ON')
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            try:
                db = connection.connection.driver_connection
                validate(db)
                target = wallet_bindings.REVISION if bindings else REVISION
                if gift_storage:
                    if bindings or bearer_storage or provisions or version(db) != provisioning.REVISION:
                        raise SchemaMismatch('Gift storage requires revision 0004')
                    target = gifts.REVISION
                    bearer.check_storage(db.execute)
                elif provisions:
                    if bindings or bearer_storage or version(db) != bearer.REVISION:
                        raise SchemaMismatch('Wallet provisioning requires revision 0003')
                    target = provisioning.REVISION
                    bearer.check_storage(db.execute)
                elif bearer_storage:
                    if bindings or version(db) != wallet_bindings.REVISION:
                        raise SchemaMismatch('Bearer storage requires revision 0002')
                    target = bearer.REVISION
                    wallet_bindings.validate_owners(db.execute('SELECT owner,status FROM wallets'))
                    wallet_bindings.check_coverage(db.execute)
                elif version(db) in (wallet_bindings.REVISION, bearer.REVISION, provisioning.REVISION, gifts.REVISION):
                    raise SchemaMismatch('Wallet bindings already installed. Use check.')
                if bindings:
                    wallet_bindings.validate_owners(db.execute('SELECT owner,status FROM wallets'))
                saved = backup_database(path, backup)
                config = Config()
                config.set_main_option('script_location', str(Path(__file__).parent / 'migrations'))
                config.attributes.update(connection=connection, oakgate_verified=True,
                                         verified_binding_upgrade=bindings, verified_bearer_upgrade=bearer_storage,
                                         verified_provisioning_upgrade=provisions,
                                         verified_gift_upgrade=gift_storage)
                command.upgrade(config, target)
                if version(db) != target or validate(db):
                    raise SchemaMismatch('Incomplete baseline after upgrade')
                result = {'revision': target, 'backup': saved}
                if bindings:
                    result['bindings'] = wallet_bindings.check_coverage(db.execute)
                if bearer_storage or provisions or gift_storage:
                    counts = bearer.check_storage(db.execute)
                    result.update(bindings=counts['personal'], bearer_wallets=counts['bearer'])
                connection.commit()
                return result
            except BaseException:
                connection.rollback()
                raise
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('check', 'check-bindings', 'upgrade', 'upgrade-bindings', 'upgrade-bearer', 'upgrade-provisioning', 'upgrade-gifts'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--database', required=True, type=Path)
        if name == 'upgrade-bindings':
            cmd.add_argument('--legacy-owners-confirmed', required=True, action='store_true')
        if name.startswith('upgrade'):
            cmd.add_argument('--backup', required=True, type=Path)
            cmd.add_argument('--writers-stopped', required=True, action='store_true',
                             help='Confirm app and every other writer are stopped')
    args = parser.parse_args()
    try:
        if args.action.startswith('check'):
            result = check(args.database, preflight=args.action == 'check-bindings')
        else:
            result = upgrade(args.database, args.backup, bindings=args.action == 'upgrade-bindings',
                             bearer_storage=args.action == 'upgrade-bearer',
                             provisions=args.action == 'upgrade-provisioning',
                             gift_storage=args.action == 'upgrade-gifts')
    except SQLAlchemyError:
        parser.exit(1, 'Migration failed; transaction rolled back. Keep the backup and investigate before retrying.\n')
    except (ValueError, OSError, sqlite3.Error, StorageError) as error:
        parser.exit(1, f'Migration refused: {error}\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
