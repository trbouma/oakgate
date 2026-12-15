# Bearer wallet storage (Phase 5B)

A personal wallet must stay linked to its original sign-in account. In a
future gift card flow, a new wallet will need to exist before its recipient
signs in. OakGate now has a way to record that distinction. Losing a
personal wallet's binding never turns it into a gift.

**There is nothing for wallet holders to do.** This release adds storage
only. Creating gifts, loading funds, spending with bearer cards and claiming
wallets remain disabled. The [offline trial](056-bearer-card-trial.md)
uses simulated funds and a separate disposable database.

## What revision 0003 stores

The optional migration adds three empty tables. It does not modify existing
custody envelopes, account bindings, payments, card credentials or handles.
It never decrypts wallet data or contacts an Acorn, mint or relay.

| Table | Purpose |
| --- | --- |
| `bearer_wallets` | Marks an existing custody owner as intentionally unbound. Each owner has at most one marker. |
| `bearer_issuances` | Associates a gift with one destination, the funding account, an idempotent request, a terminal, an optional card, state and expiry. |
| `bearer_funding` | Records one transfer per gift and asset, with a unique operation ID, amount, fee limit, state and optional encrypted evidence. |

A personal owner is the existing 64-character account key and has one
matching binding, including during pending setup. A bearer owner must use
the separate `bearer:` namespace followed by 64 lowercase hexadecimal
characters, have a marker, have no binding and remain pending. Startup
validation rejects an unclassified wallet, overlapping authority or an
active bearer wallet. Personal setup cannot activate a bearer owner.

The [proposed Android wallet flow](058-wallet-holder-gift-card.md) lets
the wallet holder issue a card directly. Revision 0003 still requires a
terminal. A later migration must support wallet-only gift provisioning
while preserving terminal attribution for existing personal card pairing.
A terminal reference grants no authority to create or fund a gift.

The new rows do not grant spending or sign-in rights. A future implementation
must verify the issuance request, credential, exact asset and amount, reconcile
delivery independently and guard transitions before enabling activation.
[Redemption](059-claim-a-gift-card.md) keeps the gift unbound. Active
bearer access and retirement still require new lifecycle checks.

## Stage 1 — Application only

Deploy compatible code through the usual commit, push and
`./refresh-app.sh` process. Keep `OAKGATE_WALLET_RESOLUTION=explicit`.
The deployment does not run a migration. Confirm the current 0002 revision,
the original binding count, healthy startup and existing wallet access.
Exercise an existing session, a fresh sign-in and an approved test card.

For a PostgreSQL Compose installation the following command is read-only.

~~~sh
docker compose exec -T app python -m app.postgres_migrations check-runtime
~~~

## Stage 2 — Separate offline maintenance

Proceed only from a verified [0002 database](053-wallet-binding-migration.md).
Rehearse on an isolated restored copy with workers and outbound payment
activity disabled. Compare a protected, consistent snapshot of all 29
existing application tables, including encrypted bytes. Keep the compatible
application image available. Older code may refuse to start on 0003.

Drain in-flight work and stop all writers, including workers and older
instances. Take a fresh backup and verify restoration before proceeding.
The acknowledgments below do not stop writers or verify a PostgreSQL backup.

### PostgreSQL

Run from the compatible maintenance environment. Use the existing
`OAKGATE_MIGRATION_DATABASE_URL` for the schema owner and
`OAKGATE_DATABASE_URL` for the restricted runtime role. Substitute the
actual runtime role for the example. Keep credentials out of command lines.

~~~sh
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations upgrade-bearer --runtime-role oakgate_runtime --writers-stopped --backup-verified
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations check-runtime
~~~

The upgrade locks the revision, wallets and bindings inside the migration
transaction. The runtime role receives SELECT only on the three new tables.
The upgrade refuses excessive grants. Keep the existing binding permissions.

### SQLite

Use the existing database and an unused private backup path. The runner
takes an additional integrity-checked backup under the writer lock.

~~~sh
python -m app.db_migrations check-bindings --database "$DB"
python -m app.db_migrations upgrade-bearer --database "$DB" --backup "$NEW_BACKUP" --writers-stopped
python -m app.db_migrations check-bindings --database "$DB"
~~~

A [SQLite-to-PostgreSQL import](033-postgresql-cutover.md) requires matching
revisions. For a 0003 source, prepare an empty 0003 target first.

### Verify before reopening

Require `0003_bearer_storage`, unchanged active and pending personal counts,
full binding coverage, zero bearer wallets and three empty new tables.
Compare the original data with the pre-upgrade snapshot. Start the compatible
application and repeat the Stage 1 checks before reopening access.

If interrupted, check the committed revision before any retry. Stop on a
mismatch. Keep writers stopped while investigating. Rollback by restoring
a verified pre-upgrade backup is appropriate only before any intervening
writes. Once writes resume, reconcile forward to avoid losing payments or
reviving revoked credentials. Never remove a binding to create a gift.

## Local verification

Run `tests/test_bearer_storage.py` with the wallet binding, migration and
Acorn boundary tests. The PostgreSQL rehearsal needs separate administrator
and restricted role URLs in `OAKGATE_BEARER_TEST_ADMIN_URL` and
`OAKGATE_BEARER_TEST_URL` for the same **empty disposable** database ending
in `_bearer_test`. It initializes the database, exercises rollback, removes
its synthetic rows for an import test and leaves test data behind.
