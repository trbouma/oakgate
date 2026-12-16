"""PostgreSQL 0006. Fixed terms for newly approved gifts only."""
from sqlalchemy import CheckConstraint, Column, LargeBinary, MetaData, inspect
from sqlalchemy.schema import AddConstraint

from app.db_diagnostics import SchemaValidationError
from app.migrations import gifts

REVISION = '0006_timed_gifts'
TERMS = (7, 30, 90)
schema = MetaData()
for original in gifts.schema.tables.values():
    original.to_metadata(schema)

lifecycle = schema.tables['gift_lifecycle']
lifecycle.append_column(Column('encrypted_disposition', LargeBinary))
# Keep the frozen 0005 definition available for preflight and existing instances.
for constraint in list(lifecycle.constraints):
    if isinstance(constraint, CheckConstraint) and str(constraint.sqltext).startswith(
            ('return_days IN', '(disposition IS NULL')):
        lifecycle.constraints.remove(constraint)

term = CheckConstraint('return_days IN (7,30,90)', name='gift_fixed_term')
decision = CheckConstraint("""
    (disposition IS NULL AND destination_wallet IS NULL AND revoked_at IS NULL AND encrypted_disposition IS NULL)
    OR (disposition IS NOT NULL AND activated_at IS NOT NULL AND deadline IS NOT NULL
        AND revoked_at IS NOT NULL AND revoked_at >= activated_at
        AND encrypted_disposition IS NOT NULL AND length(encrypted_disposition) > 0
        AND (
            (disposition = 'redeem' AND destination_wallet IS NOT NULL AND revoked_at < deadline)
            OR (disposition = 'return' AND destination_wallet IS NOT NULL
                AND destination_wallet = origin_wallet AND revoked_at >= deadline)
            OR (disposition = 'exhausted' AND destination_wallet IS NULL
                AND accepted_at IS NOT NULL AND accepted_at <= revoked_at AND retired_at IS NOT NULL)
        ))
""", name='gift_timed_disposition')
for check in (term, decision):
    lifecycle.append_constraint(check)


def upgrade_verified(connection):
    from app.postgres_migrations import normalized
    connection.exec_driver_sql('LOCK TABLE public.gift_lifecycle IN ACCESS EXCLUSIVE MODE')
    if connection.exec_driver_sql('SELECT 1 FROM public.gift_lifecycle LIMIT 1').first():
        raise SchemaValidationError('Existing gift approvals require separate policy review')
    # 0005 used PostgreSQL-assigned constraint names. Identify by verified definition.
    checks = inspect(connection).get_check_constraints('gift_lifecycle', schema='public')
    replacements = [c for c in checks if normalized(c['sqltext']).startswith(
        ('return_days=anyarray', 'dispositionisnull'))]
    if len(replacements) != 2:
        raise SchemaValidationError('Unexpected prior gift policy')
    for old in replacements:
        name = connection.dialect.identifier_preparer.quote_identifier(old['name'])
        connection.exec_driver_sql('ALTER TABLE public.gift_lifecycle DROP CONSTRAINT ' + name)
    connection.exec_driver_sql('ALTER TABLE public.gift_lifecycle ADD COLUMN encrypted_disposition BYTEA')
    for check in (term, decision):
        connection.execute(AddConstraint(check))
