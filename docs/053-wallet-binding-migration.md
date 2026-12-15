# 053 — Wallet bindings, Phase 2

**Offline maintenance plan · Optional schema revision 0002**

This is a compatibility step toward [Bearer Acorns](051-bearer-acorns.md).
It does not enable claims or change who can use a wallet. The application
still uses the Phase 1 resolver. Deploying this code alone leaves databases
on their current revision. New instances also start with the baseline.

## What changes

The migration copies each active or pending wallet's existing storage owner
into both columns of `wallet_bindings`. The account key is the primary key.
The owner is unique and references `wallets.owner`. A database constraint
requires the two values to match in this phase. An account with only
preferences has no row. There is no account discovery, wallet creation,
decryption, key rotation, relay traffic or payment operation in the migration.

After upgrade, creating or connecting a wallet inserts its binding in the
same transaction. A failed binding rolls back the new wallet. Retrying
pending setup keeps the original link. Existing wallet reads never depend
on this table. A mismatch is an investigation item, never permission to
transfer a wallet, repair a link automatically or claim an account.

## Rehearse before scheduling a change

1. Identify the exact database, deployed code and rollback image. Keep a
   build that understands both revisions. A baseline-only PostgreSQL build
   can refuse to start on 0002.
2. Use an isolated restored copy with all external workers, payment routes
   and relay access disabled. Confirm the database contains only legacy
   wallets issued under the original issuer and subject rule. The preflight
   checks the 64-character lowercase hash shape and wallet state. **A hash
   cannot prove the account that created it.** Stop for any unexplained row,
   custom provisioning, previous manual reassignment or inconsistent backup.
3. Rehearse upgrade, restart, restore and application checks. Compare the
   original 28 tables before and after upgrade using a protected, consistent
   snapshot. Compare encrypted bytes, pending setup, leases, journals,
   handles, terminals, revocation state and outstanding requests. Do not
   export wallet data into console logs.
4. For an authorized maintenance window, drain in-flight requests, stop all
   writers including workers and older instances, take a final consistent
   backup and verify restoration before proceeding. Check the counts again.
   Do not mix running versions. Each process detects its schema at startup.

## PostgreSQL

Use the existing migration connection setting `OAKGATE_MIGRATION_DATABASE_URL`
for the schema owner and `OAKGATE_DATABASE_URL` for the restricted application
role. Keep secrets out of shell commands. Use an authorized maintenance role
for the correct database. Fresh-instance provisioning may leave the schema
owner without login privileges. Do not run the application as an administrator.

The first command is read-only. The second is the explicit write step.
Substitute the actual existing runtime role if it differs. The backup flag
is an operator acknowledgment. It does not take or verify a PostgreSQL backup.

~~~sh
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations upgrade-bindings \
  --runtime-role oakgate_runtime --writers-stopped \
  --backup-verified --legacy-owners-confirmed
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations check-runtime
~~~

The upgrade requires revision 0001. It takes the existing transaction
advisory lock and locks the wallets and revision tables against concurrent
writes. The runtime role needs SELECT and INSERT on the new table. UPDATE,
DELETE and TRUNCATE privileges on it cause verification to fail. The
existing `init` command is exclusively for an empty database.

## SQLite

Use the existing database path and a new backup path on protected storage.
The upgrade accepts a supported legacy SQLite database or the adopted 0001
baseline. It acquires the write lock, makes a private SQLite backup and
applies the revisions transactionally. Never resume a fenced SQLite source.

~~~sh
python -m app.db_migrations check-bindings --database "$DB"
python -m app.db_migrations upgrade-bindings --database "$DB" \
  --backup "$NEW_BACKUP" --writers-stopped --legacy-owners-confirmed
python -m app.db_migrations check-bindings --database "$DB"
~~~

For [SQLite to PostgreSQL transfer](033-postgresql-cutover.md), use matching
schemas. A 0001 source uses an empty 0001 target. A 0002 source needs an empty
target upgraded to 0002 first. Mismatches are refused before creating the
cutover fence. The 0002 import includes bindings after wallets and compares
all 29 application tables. Keep a database transfer and a live rollout
separate.

## Before reopening

Require the 0002 revision, unchanged active and pending counts, one matching
binding per wallet, zero extras and the original application data intact.
Run the runtime check, then restart the compatible application and verify
existing account access, issuer isolation, pending retries and card behavior
with approved test accounts. Keep bearer issuance disabled.

If interrupted, check the revision and coverage before taking further action.
Never retry blindly after a lost commit response. With no intervening writes,
restore the verified pre-upgrade backup if necessary and recheck the original
schema. After payments or other writes resume, keep the compatible reader,
pause affected operations and reconcile forward. Restoring a stale backup
could discard payments or revive revoked credentials.

## Regression fixtures

Run `tests/test_wallet_bindings.py` with the migration, custody and Acorn
boundary suites. The PostgreSQL rehearsal requires a **separate empty**
database ending in `_bindings_test` and existing test roles supplied through
`OAKGATE_BINDINGS_TEST_ADMIN_URL` and `OAKGATE_BINDINGS_TEST_URL`. It creates
and upgrades the test schema, clears its synthetic rows for the import trial
and leaves revision 0002 installed. Use a fresh disposable database per run.
