"""Offline registry management. Never give OakGate the registry owner's credentials."""
import argparse
from contextlib import closing
from getpass import getpass
import os
import re
import time

from sqlalchemy.exc import SQLAlchemyError

from app.acorn_connect import PERMISSIONS, Refused, digest, scopes
from app.database import PostgresConnection, StorageError, postgres_engine


def register(db, app_id, name, origin, secret, permissions):
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    if (not re.fullmatch(r'[a-z][a-z0-9-]{0,62}', app_id)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 .-]{0,63}', name)
            or len(origin) > 261 or not re.fullmatch(rf'https://{label}(?:\.{label})*\.[a-z]{{2,63}}', origin)):
        raise Refused
    db.execute("""INSERT INTO acorn_connect.applications(app_id,name,origin,digest,permissions)
                  VALUES(?,?,?,?,?)""", (app_id, name, origin, digest(secret), scopes(permissions)))


def disable(db, app_id):
    result = db.execute("""UPDATE acorn_connect.applications SET disabled_at=?
                           WHERE app_id=? AND disabled_at IS NULL""", (int(time.time()), app_id))
    if result.rowcount != 1:
        raise Refused


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    add = commands.add_parser('register')
    add.add_argument('app_id')
    add.add_argument('--name', required=True)
    add.add_argument('--origin', required=True)
    add.add_argument('--permission', action='append', choices=PERMISSIONS, required=True)
    commands.add_parser('disable').add_argument('app_id')
    args = parser.parse_args()
    try:
        secret = getpass('Independent 32-byte application secret (lowercase hex): ') if args.action == 'register' else None
        engine = postgres_engine(os.environ['OAKGATE_CONNECT_ADMIN_URL'])
        try:
            with closing(PostgresConnection(engine.connect())) as db, db:
                if args.action == 'register':
                    register(db, args.app_id, args.name, args.origin, secret, args.permission)
                else:
                    disable(db, args.app_id)
        finally:
            engine.dispose()
    except (KeyError, Refused, ValueError, StorageError, SQLAlchemyError):
        parser.error('Registry operation failed. Verify configuration and registry state before retrying.')


if __name__ == '__main__':
    main()
