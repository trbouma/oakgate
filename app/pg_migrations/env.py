from alembic import context
config = context.config
connection = config.attributes.get('connection')
if (connection is None or connection.dialect.name != 'postgresql'
        or not (config.attributes.get('oakgate_empty_database')
                or config.attributes.get('verified_binding_upgrade')
                or config.attributes.get('verified_bearer_upgrade')
                or config.attributes.get('verified_provisioning_upgrade')
                or config.attributes.get('verified_gift_upgrade')
                or config.attributes.get('verified_timed_upgrade'))
        or context.is_offline_mode()):
    raise RuntimeError('Use python -m app.postgres_migrations with the verified offline runner')
context.configure(connection=connection, transactional_ddl=True)
with context.begin_transaction():
    context.run_migrations()
