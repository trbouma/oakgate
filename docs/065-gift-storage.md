# Gift lifecycle and settlement storage

**065 · Phase 5C.2 · Optional revision `0005_gift_settlement`**

A prepared gift can contain Cash and several kinds of Clear credit.
If a transfer is interrupted, OakGate needs to remember exactly what
the giver approved, which assets arrived and where any outstanding
value belongs. This revision adds space for those records. It leaves
personal wallets, login bindings and existing cards alone.

**Live gift funding remains disabled.** There is no new route, NFC
writer, checkout authorization or background job. Starting OakGate on
[revision 0004](060-wallet-provisioning.md) does not upgrade the database.
The preparation flag retains its existing meaning. No provisioning
record becomes an approval automatically.

## What the migration adds

| Table | Purpose | Safeguards |
| --- | --- | --- |
| `gift_lifecycle` | One approval per initialized provision, original wallet ID, card generation, return policy, acceptance, disposition and closure | A return requires the original wallet, an expired deadline and no acceptance. Retirement requires revocation and encrypted closure evidence. |
| `gift_reservations` | Track a checkout that may still settle across the deadline | A unique partial index permits one unresolved reservation per gift. A declined payment can be resolved without accepting the gift. |
| `gift_transfers` | Persist per-asset funding and disposition terms, net amount, fees, event ID, evidence and worker lease | Operation IDs and recorded events are unique. Confirmation requires evidence. Uncertain work must remain blocked. |

All three tables start empty. The original provision identifies the pending
bearer wallet. A separate reference to the original personal wallet protects
return routing from later login changes. Return periods are 7, 30 or 90
days from activation, or zero for no deadline. The deadline and work queue
have indexes. PostgreSQL grants the runtime role read-only access to these
tables. It retains the existing restricted preparation grants.

## What survives a restart

The internal storage adapter saves an already authorized approval and
all funding intents in one transaction. It checks the stored provision,
identity binding, pending recipient, exact assets and limits. It encrypts
the original terms using the custody store and scopes each quote to its
operation reference. A conflicting insert rolls back. Reload checks the
sealed data against the recorded fees, amounts, keysets and operation IDs
without contacting a mint or requesting a fresh quote.

OakGate stores the approved plan. Acorn's separate encrypted transfer
journal contains the recovery information for a specific swap. Protect
both stores and their keys. A database restore alone cannot recover a
lost mint response. Never replay an ordinary send to repair an ambiguous
operation. See [the settlement audit](064-gift-transfer-audit.md).

The approval adapter is exercised offline. No production code calls it.
The database enforces row consistency and uniqueness. Future transactional
code must enforce transition order, the first valid claimant, spending
exclusion and final settlement checks. A recorded approval does not
authorize a new debit. A reservation, deadline or empty balance cannot
by itself authorize retirement. See [acceptance and return policy](062-gift-lifecycle.md).

## Offline rehearsal and rollout

1. Deploy compatible code first while keeping revision 0004. Check ordinary
   wallet login, Cash, Clear, POS, NFC and recovery flows. Keep gift funding off.
2. Make a protected backup and prove it restores to an isolated database.
   Rehearse the upgrade there. Compare existing rows, wallet bindings,
   pending gifts and runtime grants. Stop on any unexpected difference.
3. For a separately approved maintenance window, stop all writers and
   verify a current backup. Use the migration role for PostgreSQL DDL
   and the restricted role for the runtime check. Replace the example
   role with the actual runtime role. Keep credentials out of command arguments.

~~~sh
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations upgrade-gifts --runtime-role oakgate_runtime --writers-stopped --backup-verified
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations check-runtime
~~~

For SQLite use an unused backup filename. The runner creates and verifies
the backup before changing the schema.

~~~sh
python -m app.db_migrations check-bindings --database "$DB"
python -m app.db_migrations upgrade-gifts --database "$DB" --backup "$NEW_BACKUP" --writers-stopped
python -m app.db_migrations check-bindings --database "$DB"
~~~

Both runners require exactly revision 0004. Do not run a generic upgrade
or stamp the database. Verify the three tables are empty and prior records
match before restarting writers. Older application builds do not recognize
0005. If a check fails, keep writers stopped, inspect the actual revision
and restore the verified backup with matching code when necessary.
Never roll back over later financial activity without reconciliation.

## Reproduce the checks

Run `.venv/bin/python -B -m pytest -q tests/test_gift_storage.py`.
The PostgreSQL case needs an empty disposable database named with the
suffix `_gift_test`. Set `OAKGATE_GIFT_TEST_ADMIN_URL` and
`OAKGATE_GIFT_TEST_URL` for separate migration and restricted roles
on that same disposable database. Never point these tests at a real instance.
