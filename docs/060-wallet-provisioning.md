# Preparing a gift Acorn with Cash and Clear credits

**060 · Phase 5C · Internal implementation, disabled by default**

An OakGate wallet holder can plan a gift in Cash, Clear credits, or both.
This stage prepares one separate Acorn for the whole gift. It saves the
plan without moving or reserving money. There is no new button in the
Android wallet yet. No POS app, terminal registration or recipient login
is needed for preparation.

## Example

Alice plans a gift with 1,000 sats and 20 community credits. A second
community also calls its unit “credit”. OakGate must match the mint and
unit Alice chose. If she has only 15 credits at that mint, preparation
stops even if another community's balance would cover the difference.

| Requested gift | Balance checks |
| --- | --- |
| Cash only | Check the amount in sats. No Clear lookup is required. |
| Clear only | Check each exact mint and unit. No Cash amount is required. |
| Cash and Clear | Check every amount independently. Never substitute assets. |

These checks use current balances. Approval, fees and final balance checks
belong to funding. A successful preparation gives Alice no management
session or recovery material for the new wallet.

## How preparation works

1. Require the existing wallet session, a valid form token, explicit
   resolution and an active personal binding. The server determines the
   funder. The form supplies a request key and the requested amounts.
2. Require positive integer amounts within configured per-asset limits.
   Match Clear assets by mint URL and exact unit using the same identifier
   as Send. Combine balances across keysets only within that asset.
3. Use the Acorn adapter to prepare new material. Commit encrypted custody,
   a bearer marker and the encrypted gift plan together before relay
   initialization. A conflict or interrupted transaction leaves no partial
   gift. No account binding, payment, public handle or card is created.
4. Use a temporary lease on the new wallet during initialization. Retry
   with the same account and request key after interruption. Reuse the
   original saved Acorn. A different asset plan with the same key is
   rejected. A completed retry returns the original preparation ID.
5. Record successful initialization separately from wallet activation.
   The custody row stays pending, outside normal wallet access, POS use
   and active wallet inbox polling.

If an external operation is interrupted after the database commit, retry
the original request. A crashed worker's lease expires after 90 seconds.
Issuing a new request key can create another gift. Future clients must
retain the original request key through retries.

## Storage and permissions

Optional revision `0004_wallet_provisioning` adds `bearer_provisions` to
[revision 0003](057-bearer-storage.md). The table links one pending bearer
owner to a funding account and request key. The encrypted plan preserves
the selected assets and amounts. The initialization timestamp records
completion. Existing terminal-based issuance and funding rows stay intact.

The PostgreSQL runtime gains permission to insert bearer markers, insert
and read preparation records, and update only the initialization timestamp
on those records. Issuance and funding tables remain read-only. SQLite
uses the same application checks and relies on database file permissions.

## Staged rollout

Deploy compatible application code first. Keep explicit wallet resolution
and `OAKGATE_GIFT_PREPARATION=false`. Restarting the app leaves 0003 in
place. Check existing sessions, personal cards, active and pending wallets
and the current binding count before considering a migration.

Use a separate maintenance window. Follow the [backup and restore
procedure](057-bearer-storage.md) and rehearse with a restored copy first.
Drain requests, stop all writers, then take and verify the final backup.
Compare all 32 original application tables and the audit sequence. The
commands below require the existing migration and runtime environments.
Substitute the actual runtime role. Confirmation flags do not create a
PostgreSQL backup.

~~~sh
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations upgrade-provisioning --runtime-role oakgate_runtime --writers-stopped --backup-verified
python -m app.postgres_migrations check-bindings
python -m app.postgres_migrations check-runtime
~~~

For SQLite use an existing 0003 database and a new private backup path.

~~~sh
python -m app.db_migrations check-bindings --database "$DB"
python -m app.db_migrations upgrade-provisioning --database "$DB" --backup "$NEW_BACKUP" --writers-stopped
python -m app.db_migrations check-bindings --database "$DB"
~~~

Require unchanged original data and bindings, the expected revision and
an empty preparation table before restarting. A failed check requires
investigation. Keep a compatible application image. Restoring the old
database after new writes could lose payments or revive revoked cards.

## Local verification and limits

The test harness alone mounts a wallet action. The application exposes
no public provisioning route. To construct the internal service, set
`OAKGATE_GIFT_PREPARATION=true` on a disposable explicit-mode 0004 instance
and provide `OAKGATE_GIFT_LIMITS` as a JSON array. Each amount is an
operator ceiling per gift. Omitted assets are disabled. The following
values are illustrations for isolated tests.

~~~json
[
  {"asset":"cash","amount":1000},
  {"asset":"clear","mint":"https://community.invalid","unit":"credit","amount":20}
]
~~~

Run `tests/test_gift_provisioning.py`, `tests/test_bearer_storage.py` and
`tests/test_acorn_boundary.py`. The new PostgreSQL rehearsal requires
`OAKGATE_PROVISION_TEST_ADMIN_URL` and `OAKGATE_PROVISION_TEST_URL` for the
same empty disposable database ending in `_provision_test`. It removes
its synthetic rows for an import test and leaves test data behind.
Local tests simulate relay and balance responses. No real credits move.

Before exposing the wallet action, verify the native Android capability,
add limits on outstanding drafts and a cancellation policy, and rehearse
against a controlled relay. [Writing the card](058-wallet-holder-gift-card.md)
and funding need separate implementation. Recheck each fee and balance
before approval. Activate only after every transfer is confirmed.
[Claiming](059-claim-a-gift-card.md) remains a later step.
