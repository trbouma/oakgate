"""Check PostgreSQL, initialize an empty target or explicitly upgrade storage."""
import argparse
import os
from pathlib import Path
import re

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.database import postgres_engine, WRITE_LOCK
from app.db_diagnostics import SchemaValidationError, diagnostic
from app.postgres_schema import metadata, with_bindings
from app.migrations import bearer, gifts, provisioning, timed_gifts, wallet_bindings

REVISION = '0001_postgres_schema'


def normalized(value):
    # PostgreSQL reports text IN lists as = ANY(ARRAY[...]) with text casts.
    value = str(value).replace('::text', '') if value is not None else value
    value = re.sub(r'::[a-z ]+|[()\s]', '', '' if value is None else str(value)).lower()
    value = re.sub(r"(\w+)in('[a-z]+'(?:,'[a-z]+')+)", r"\1=anyarray[\2]", value)
    return re.sub(r'(\w+)in([0-9,]+)', r'\1=anyarray[\2]', value)


def verify(connection, *, runtime=False):
    inspector = inspect(connection)
    if connection.execute(text('SHOW server_encoding')).scalar_one() != 'UTF8':
        raise SchemaValidationError('PostgreSQL must use UTF8 encoding')
    if inspector.get_view_names(schema='public') or connection.execute(text("SELECT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal)")).scalar_one():
        raise SchemaValidationError('Unexpected PostgreSQL views or triggers')
    tables = set(inspector.get_table_names(schema='public'))
    if 'alembic_version' not in tables:
        raise SchemaValidationError('Missing PostgreSQL revision')
    revisions = connection.execute(text('SELECT version_num FROM alembic_version')).scalars().all()
    if revisions == [REVISION]:
        schema = metadata
    elif revisions == [wallet_bindings.REVISION]:
        schema = with_bindings
    elif revisions == [bearer.REVISION]:
        schema = bearer.schema
    elif revisions == [provisioning.REVISION]:
        schema = provisioning.schema
    elif revisions == [gifts.REVISION]:
        schema = gifts.schema
    elif revisions == [timed_gifts.REVISION]:
        schema = timed_gifts.schema
    else:
        raise SchemaValidationError('PostgreSQL revision mismatch')
    if tables != set(schema.tables) | {'alembic_version'}:
        raise SchemaValidationError('Missing or unexpected PostgreSQL tables')
    for table in schema.tables.values():
        columns = inspector.get_columns(table.name, schema='public')
        if [c['name'] for c in columns] != list(table.columns.keys()):
            raise SchemaValidationError('PostgreSQL column mismatch: ' + table.name)
        for actual, expected in zip(columns, table.columns):
            if (str(actual['type'].compile(dialect=connection.dialect)) != str(expected.type.compile(dialect=connection.dialect))
                    or actual['nullable'] != expected.nullable):
                raise SchemaValidationError('PostgreSQL type/nullability mismatch: ' + table.name)
            if expected.identity is not None:
                if actual.get('identity') is None:
                    raise SchemaValidationError('Missing audit identity sequence')
            elif normalized(actual.get('default')) != normalized(expected.server_default.arg if expected.server_default else None):
                raise SchemaValidationError('PostgreSQL default mismatch: ' + table.name)
        if inspector.get_pk_constraint(table.name, schema='public')['constrained_columns'] != [c.name for c in table.primary_key]:
            raise SchemaValidationError('PostgreSQL primary key mismatch')
        from sqlalchemy import UniqueConstraint, CheckConstraint
        expected_unique = sorted(tuple(c.name for c in x.columns) for x in table.constraints if isinstance(x, UniqueConstraint))
        actual_unique = sorted(tuple(x['column_names']) for x in inspector.get_unique_constraints(table.name, schema='public'))
        if actual_unique != expected_unique:
            raise SchemaValidationError('PostgreSQL uniqueness mismatch: ' + table.name)
        checks = sorted(normalized(x.sqltext) for x in table.constraints if isinstance(x, CheckConstraint) and not x.info.get("sqlite_only"))
        if sorted(normalized(x['sqltext']) for x in inspector.get_check_constraints(table.name, schema='public')) != checks:
            raise SchemaValidationError('PostgreSQL check constraint mismatch: ' + table.name)
        indexes = {x['name']: x for x in inspector.get_indexes(table.name, schema='public') if not x.get('duplicates_constraint')}
        if set(indexes) != {x.name for x in table.indexes}:
            raise SchemaValidationError('PostgreSQL index mismatch: ' + table.name)
        for index in table.indexes:
            actual = indexes[index.name]
            if (actual['column_names'] != [c.name for c in index.columns] or actual['unique'] != index.unique
                    or normalized(actual.get('dialect_options', {}).get('postgresql_where')) != normalized(index.dialect_options['postgresql']['where'])):
                raise SchemaValidationError('PostgreSQL index definition mismatch: ' + index.name)
    if schema in (bearer.schema, provisioning.schema, gifts.schema, timed_gifts.schema):
        tables = bearer.TABLES + ((provisioning.drafts,) if schema is not bearer.schema else ())
        if schema in (gifts.schema, timed_gifts.schema):
            tables += gifts.TABLES
        for table in tables:
            keys = inspector.get_foreign_keys(table.name, schema='public')
            expected = sorted((fk.parent.name, fk.column.table.name, fk.column.name)
                              for fk in table.foreign_keys)
            actual = sorted((fk['constrained_columns'][0], fk['referred_table'], fk['referred_columns'][0])
                            for fk in keys if fk['referred_schema'] in (None, 'public')
                            and not fk['options'] and len(fk['constrained_columns']) == 1)
            if actual != expected or len(keys) != len(expected):
                raise SchemaValidationError('Incorrect bearer reference: ' + table.name)
        if runtime:
            role = connection.exec_driver_sql('SELECT current_user').scalar_one()
            if schema is not bearer.schema:
                verify_provisioning_grants(connection, role)
                if schema in (gifts.schema, timed_gifts.schema):
                    verify_bearer_grants(connection, role, gifts.TABLES)
            else:
                verify_bearer_grants(connection, role)
    if schema in (with_bindings, bearer.schema, provisioning.schema, gifts.schema, timed_gifts.schema):
        keys = inspector.get_foreign_keys('wallet_bindings', schema='public')
        if (len(keys) != 1 or keys[0]['constrained_columns'] != ['owner']
                or keys[0]['referred_schema'] not in (None, 'public')
                or keys[0]['referred_table'] != 'wallets'
                or keys[0]['referred_columns'] != ['owner'] or keys[0]['options']):
            raise SchemaValidationError('Incorrect wallet binding reference')
        if runtime:
            verify_binding_grants(connection, connection.exec_driver_sql('SELECT current_user').scalar_one())
    if runtime:
        unsafe = connection.execute(text("SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR has_schema_privilege(current_user,'public','CREATE') FROM pg_roles WHERE rolname=current_user")).scalar_one()
        unsafe = unsafe or connection.execute(text("SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','S') AND pg_has_role(current_user,c.relowner,'USAGE'))")).scalar_one()
        if unsafe:
            raise SchemaValidationError('Use a restricted PostgreSQL runtime role, not the migration administrator')
        if not connection.execute(text("SELECT has_table_privilege(current_user,'public.alembic_version','SELECT')")).scalar_one():
            raise SchemaValidationError('Runtime revision read grant missing')
        for table in metadata.tables:
            if not connection.execute(text("SELECT has_table_privilege(current_user,:name,'SELECT') AND has_table_privilege(current_user,:name,'INSERT') AND has_table_privilege(current_user,:name,'UPDATE') AND has_table_privilege(current_user,:name,'DELETE')"), {'name': 'public.'+table}).scalar_one():
                raise SchemaValidationError('Runtime table grants missing')
        if not connection.execute(text("SELECT has_sequence_privilege(current_user,'public.pos_audit_id_seq','USAGE')")).scalar_one():
            raise SchemaValidationError('Runtime sequence grant missing')

    return revisions[0]


def verify_binding_grants(connection, role):
    for privilege in ('SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'):
        granted = connection.execute(text(
            "SELECT has_table_privilege(:role,'public.wallet_bindings',:privilege)"
        ), {'role': role, 'privilege': privilege}).scalar_one()
        if granted != (privilege in ('SELECT', 'INSERT')):
            raise SchemaValidationError('Unexpected wallet binding privileges')


def verify_bearer_grants(connection, role, tables=bearer.TABLES):
    for table in tables:
        valid = connection.execute(text("""
            SELECT has_table_privilege(:role,:name,'SELECT')
            AND NOT has_table_privilege(:role,:name,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            AND NOT has_any_column_privilege(:role,:name,'INSERT,UPDATE,REFERENCES')
        """), {'role': role, 'name': 'public.' + table.name}).scalar_one()
        if not valid:
            raise SchemaValidationError('Bearer storage must be read-only for the runtime role')


def verify_provisioning_grants(connection, role):
    verify_bearer_grants(connection, role, (bearer.issuances, bearer.funding))
    for table in (bearer.wallets, provisioning.drafts):
        params = {'role': role, 'name': 'public.' + table.name}
        valid = connection.execute(text("""
            SELECT has_table_privilege(:role,:name,'SELECT')
            AND NOT has_table_privilege(:role,:name,'DELETE,TRUNCATE,REFERENCES,TRIGGER')
            AND NOT has_any_column_privilege(:role,:name,'REFERENCES')
        """), params).scalar_one()
        if not valid:
            raise SchemaValidationError('Invalid provisioning permissions')
        for column in table.columns:
            insert, update = connection.execute(text("""
                SELECT has_column_privilege(:role,:name,:col,'INSERT'),
                       has_column_privilege(:role,:name,:col,'UPDATE')
            """), dict(params, col=column.name)).one()
            if (insert, update) != (column.name != 'initialized_at', column.name == 'initialized_at'):
                raise SchemaValidationError('Invalid provisioning column permissions')


def upgrade_bearer(url, runtime_role):
    return _upgrade_storage(url, runtime_role, provisions=False)


def upgrade_provisioning(url, runtime_role):
    return _upgrade_storage(url, runtime_role, provisions=True)


def upgrade_gifts(url, runtime_role):
    return _upgrade_storage(url, runtime_role, provisions=False, gift_storage=True)


def upgrade_timed_gifts(url, runtime_role):
    return _upgrade_storage(url, runtime_role, provisions=False, timed=True)


def _upgrade_storage(url, runtime_role, *, provisions, gift_storage=False, timed=False):
    if timed:
        source, target = gifts.REVISION, timed_gifts.REVISION
    elif gift_storage:
        source, target = provisioning.REVISION, gifts.REVISION
    elif provisions:
        source, target = bearer.REVISION, provisioning.REVISION
    else:
        source, target = wallet_bindings.REVISION, bearer.REVISION
    if not re.fullmatch('[a-z_][a-z0-9_]{0,62}', runtime_role or ''):
        raise SchemaValidationError('Specify the existing runtime role')
    engine = postgres_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': WRITE_LOCK})
            connection.exec_driver_sql('LOCK TABLE public.wallets, public.alembic_version IN SHARE ROW EXCLUSIVE MODE')
            if verify(connection) != source:
                raise SchemaValidationError('Storage upgrade requires revision ' + source[:4])
            connection.exec_driver_sql('LOCK TABLE public.wallet_bindings IN SHARE ROW EXCLUSIVE MODE')
            verify_binding_grants(connection, runtime_role)
            if timed:
                verify_bearer_grants(connection, runtime_role, gifts.TABLES)
            if gift_storage or timed:
                verify_provisioning_grants(connection, runtime_role)
                connection.exec_driver_sql(
                    'LOCK TABLE public.bearer_wallets, public.bearer_provisions IN SHARE ROW EXCLUSIVE MODE')
            elif provisions:
                verify_bearer_grants(connection, runtime_role)
                connection.exec_driver_sql('LOCK TABLE public.bearer_wallets IN SHARE ROW EXCLUSIVE MODE')
            cfg = Config()
            cfg.set_main_option('script_location', str(Path(__file__).parent / 'pg_migrations'))
            cfg.attributes.update(connection=connection, verified_bearer_upgrade=target == bearer.REVISION,
                                  verified_gift_upgrade=gift_storage, verified_timed_upgrade=timed,
                                  verified_provisioning_upgrade=provisions)
            command.upgrade(cfg, target)
            role = connection.dialect.identifier_preparer.quote_identifier(runtime_role)
            if timed:
                verify_bearer_grants(connection, runtime_role, gifts.TABLES)
            elif gift_storage:
                for table in gifts.TABLES:
                    connection.exec_driver_sql('GRANT SELECT ON public.' + table.name + ' TO ' + role)
                verify_bearer_grants(connection, runtime_role, gifts.TABLES)
            elif provisions:
                connection.exec_driver_sql('GRANT INSERT ON public.bearer_wallets TO ' + role)
                connection.exec_driver_sql(
                    'GRANT SELECT, INSERT (id,owner,funder,request_key,encrypted_plan,created_at), '
                    'UPDATE (initialized_at) ON public.bearer_provisions TO ' + role)
                verify_provisioning_grants(connection, runtime_role)
            else:
                for table in bearer.TABLES:
                    connection.exec_driver_sql('GRANT SELECT ON public.' + table.name + ' TO ' + role)
                verify_bearer_grants(connection, runtime_role)
            if verify(connection) != target:
                raise SchemaValidationError('Storage upgrade incomplete')
            return bearer.check_storage(connection.exec_driver_sql)
    finally:
        engine.dispose()


def upgrade_bindings(url, runtime_role):
    """Offline, transactional 0001 → 0002. Existing wallet rows stay untouched."""
    if not re.fullmatch('[a-z_][a-z0-9_]{0,62}', runtime_role or ''):
        raise SchemaValidationError('Specify the existing runtime role')
    engine = postgres_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': WRITE_LOCK})
            connection.exec_driver_sql('LOCK TABLE public.wallets, public.alembic_version IN SHARE ROW EXCLUSIVE MODE')
            if verify(connection) != REVISION:
                raise SchemaValidationError('Expected revision 0001. Use check for an upgraded database.')
            if not connection.execute(text(
                "SELECT has_table_privilege(:role,'public.wallets','INSERT')"
            ), {'role': runtime_role}).scalar_one():
                raise SchemaValidationError('Expected an existing wallet writer role')
            cfg = Config()
            cfg.set_main_option('script_location', str(Path(__file__).parent / 'pg_migrations'))
            cfg.attributes.update(connection=connection, verified_binding_upgrade=True)
            command.upgrade(cfg, wallet_bindings.REVISION)
            role = connection.dialect.identifier_preparer.quote_identifier(runtime_role)
            connection.exec_driver_sql('GRANT SELECT, INSERT ON public.wallet_bindings TO ' + role)
            if verify(connection) != wallet_bindings.REVISION:
                raise SchemaValidationError('Binding upgrade incomplete')
            verify_binding_grants(connection, runtime_role)
            return wallet_bindings.check_coverage(connection.exec_driver_sql)
    finally:
        engine.dispose()


def initialize(url):
    engine = postgres_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': WRITE_LOCK})
            if inspect(connection).get_table_names(schema='public') or inspect(connection).get_view_names(schema='public'):
                raise SchemaValidationError('PostgreSQL target must be empty; no existing tables will be replaced')
            cfg = Config()
            cfg.set_main_option('script_location', str(Path(__file__).parent / 'pg_migrations'))
            cfg.attributes.update(connection=connection, oakgate_empty_database=True)
            command.upgrade(cfg, REVISION)
            verify(connection)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['init', 'check', 'check-runtime', 'check-bindings', 'upgrade-bindings', 'upgrade-bearer', 'upgrade-provisioning', 'upgrade-gifts', 'upgrade-timed-gifts'])
    parser.add_argument('--runtime-role')
    parser.add_argument('--writers-stopped', action='store_true')
    parser.add_argument('--backup-verified', action='store_true')
    parser.add_argument('--legacy-owners-confirmed', action='store_true')
    args = parser.parse_args()
    if args.action in ('upgrade-bearer', 'upgrade-provisioning', 'upgrade-gifts', 'upgrade-timed-gifts') and not (args.runtime_role and args.writers_stopped and args.backup_verified):
        parser.error('Confirm stopped writers, verified backup and the runtime role')
    if args.action == 'upgrade-bindings' and not (args.runtime_role and args.writers_stopped
            and args.backup_verified and args.legacy_owners_confirmed):
        parser.error('Confirm stopped writers, verified backup, legacy owners and the runtime role')
    # No URL command argument, so credentials aren't placed in shell history/process args.
    url = os.getenv('OAKGATE_DATABASE_URL' if args.action == 'check-runtime' else 'OAKGATE_MIGRATION_DATABASE_URL', '')
    phase = 'configuration'
    try:
        revision = REVISION
        if args.action == 'upgrade-timed-gifts':
            phase = 'timed_gift_upgrade'
            counts = upgrade_timed_gifts(url, args.runtime_role)
            print('Fixed terms installed. Run check-runtime before restarting.', counts)
            return
        if args.action == 'upgrade-gifts':
            phase = 'gift_storage_upgrade'
            counts = upgrade_gifts(url, args.runtime_role)
            print('Gift storage installed. Run check-runtime before restarting.', counts)
            return
        if args.action == 'upgrade-provisioning':
            phase = 'provisioning_upgrade'
            counts = upgrade_provisioning(url, args.runtime_role)
            print('Provisioning storage installed. Run check-runtime before restarting.', counts)
            return
        if args.action == 'upgrade-bearer':
            phase = 'bearer_upgrade'
            counts = upgrade_bearer(url, args.runtime_role)
            print('Bearer storage installed. Run check-runtime before restarting.', counts)
            return
        if args.action == 'upgrade-bindings':
            phase = 'binding_upgrade'
            count = upgrade_bindings(url, args.runtime_role)
            print(f'Wallet bindings installed: {count}. Run check-runtime before restarting.')
            return
        if args.action == 'init':
            phase = 'initialization'
            initialize(url)
        else:
            engine = postgres_engine(url)
            try:
                phase = 'connection'
                with engine.connect() as connection:
                    connection.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                    phase = 'schema_and_permissions'
                    revision = verify(connection, runtime=args.action == 'check-runtime')
                    if revision in (bearer.REVISION, provisioning.REVISION, gifts.REVISION, timed_gifts.REVISION):
                        counts = bearer.check_storage(connection.exec_driver_sql)
                        print('Wallet bindings verified:', counts['personal'])
                        print('Pending bearer wallets:', counts['bearer'])
                    if args.action == 'check-bindings':
                        counts = wallet_bindings.validate_owners(
                            connection.exec_driver_sql('SELECT w.owner,w.status FROM wallets w JOIN wallet_bindings b ON w.owner=b.owner'
                                                       if revision in (bearer.REVISION, provisioning.REVISION, gifts.REVISION, timed_gifts.REVISION) else 'SELECT owner,status FROM wallets'))
                        print('Wallet counts:', counts)
                    if revision == wallet_bindings.REVISION:
                        count = wallet_bindings.check_coverage(connection.exec_driver_sql)
                        print(f'Wallet bindings verified: {count}')
            finally:
                engine.dispose()
    except Exception as error:
        parser.exit(1, 'PostgreSQL schema operation refused: ' + diagnostic(error, phase) + '\nNo automatic retry.\n')
    print('PostgreSQL schema verified: ' + revision + '. No application rows changed.')

if __name__ == '__main__':
    main()
