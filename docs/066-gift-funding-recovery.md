# Recovering an interrupted gift payment

**066 · Phase 5C.3 · Internal funding and operator reconciliation**

Alice wants to give Bob 5 sats and 8 credits from each of two communities.
Cash arrives, then the first credit issuer stops responding. OakGate must
remember which amounts arrived, avoid charging Cash again and keep the
card inactive. Only the original transfer can complete the missing payment.

The [Android workflow](061-android-create-gift-card.md) is still proposed.
The [optional funding pilot](069-gift-activation.md) adds a separately gated wallet action.
There is no startup worker, automatic migration or change to the runtime role. Enabling gift
preparation cannot move money. The operator command handles existing
attempts only.

## Spending reservations on revision 0005

The existing [settlement tables](065-gift-storage.md) provide the durable
reservation. No synthetic long-lived wallet lease or schema change is needed.

1. Verify the sealed review, provision, funder binding, pending unbound
   gift, custody identities, allowed relay, verified generation, return
   period, issuer, unit, net amount and fees. The caller must independently
   verify the credential and obtain the giver's approval. The trial uses
   a five-minute window for initiating each leg.
2. Under the ordinary custody write lock, reject a busy wallet, another
   outstanding funding operation or an ordinary payment still sending or
   uncertain. Commit one transfer as started. Release the SQL lock before
   calling Acorn. Recheck earlier confirmations against the journal.
3. An unresolved funding row in started, held or submitted state prevents
   the same giver acquiring the ordinary wallet lease. This also defers
   other operations that share the lease, including inbox processing.
   Other owners remain available. Older schema revisions skip the check.
   Between confirmed legs the giver can spend normally. Acorn must recheck
   inventory and fees for every new debit.
4. Acorn owns the swap, original event and receipt. Confirm each asset
   independently. Different Clear issuers remain distinct even when their
   units match. Committing confirmation releases the reservation.
   A fully confirmed batch still leaves the gift pending and inactive.

## Worker crashes

Each attempt has a random worker token and a 90-second lease. While the
sealed preflight marker remains, the worker has not passed Acorn's
reservation checkpoint. A failed preflight can release immediately. After
a crash the operator can return an expired preflight to approved. An old
worker then fails its token check before it can reserve inputs.

For both Cash and Clear, OakGate passes Acorn a synchronous
`before_reserve` callback. Acorn calls it after a new insert wins the
journal's uniqueness checks and before committing that insert or sending
a swap. OakGate checks the operation ID, worker token, unexpired lease
and sealed marker. It commits removal of the marker before returning
`True`. A stale worker raises an error and Acorn rolls back the tentative
insert. The callback never reopens the journal.

OakGate uses `TransferJournal.checked_status()` to verify the original
quote, recipient and relay before recovery and confirmation. Acorn
returns only public progress. A mismatch stops recovery. Once the
marker is consumed, timeouts and missing evidence cannot release the
reservation. An expired lease permits reconciliation of the original
operation only. A late worker cannot commit over its successor. A prior
confirmation can be checked again without another debit. A change in
the operator's amount limits blocks new funding and allows recovery of
the original approved transfer.

**A missing journal after dispatch can block the giver indefinitely.**
This includes a crash between removing the marker and persisting the
journal. Stop and investigate. Preserve both stores and their keys.
Never substitute an empty journal, reset a row manually or send a
replacement payment. Restore and reconcile matching evidence before
allowing further spending. The command provides no forced unlock.

## Operator procedure

Use an isolated maintenance process with explicit wallet resolution,
the existing restricted PostgreSQL URL, custody key, mint and allowed
relay configuration. The normal web service needs no worker credentials.
Recovery skips handle synchronization and never starts the web app.

~~~sh
python -m app.gift_recovery pending
python -m app.gift_recovery reconcile "$OPERATION_ID"
~~~

The first command lists up to 100 due operations without wallet details.
A delayed receipt normally becomes due after 60 seconds. Reconciliation
requires the dedicated role URL in `OAKGATE_GIFT_WORKER_URL`, the existing
single-host journal path in `OAKGATE_GIFT_JOURNAL` and its separate
`OAKGATE_GIFT_JOURNAL_KEY`. Supply secrets through protected configuration.
Use the same database URL parameters as the runtime except for credentials.
The journal must already exist. Run the command where the original journal
is mounted. Recovery can complete an interrupted swap or delivery.

- `confirmed` means the specified operation has delivery evidence.
- `unsubmitted` means the worker was stopped before dispatch. No debit
  was started. Obtain fresh authorization before initiating funding.
- A nonzero exit requires investigation. Check the original journal,
  worker lease, custody identities and database permissions. No automatic
  follow-on debit, checkout or card activation occurs.

### Dedicated worker permissions

Use a separate login without role memberships, ownership, schema creation
or elevated privileges. In addition to database connect and public schema
usage, the isolated test grants only the following table privileges.
These are rehearsal examples. No grants have been applied to Beelink.

~~~sql
GRANT SELECT ON alembic_version, wallets, wallet_bindings, outgoing_payments,
    bearer_wallets, bearer_provisions, gift_lifecycle, gift_transfers TO funding;
GRANT UPDATE (state, event_id, encrypted_evidence, lease, lease_until, next_attempt)
    ON gift_transfers TO funding;
~~~

The writer checks the database target and effective grants at startup.
Keep the ordinary runtime's gift tables read-only. Deploy the reservation
check to every wallet writer before authorizing any funding. An older
writer cannot see this spending exclusion. Do not roll back to an older
writer while outstanding transfers exist.

## Isolated verification

Run from OakGate with the matching sibling Acorn checkout. The PostgreSQL
trials need local initdb, pg_ctl, psql, pg_dump and pg_restore from the
same PostgreSQL installation on PATH. Each case creates its own
temporary cluster with TCP disabled and a private Unix socket, bootstraps
the schema with separate roles, imports synthetic wallets and stops the
cluster on exit. It does not use an existing database URL.

~~~sh
OAKGATE_TRIAL_PG_MAJOR=17 .venv/bin/python -B -m pytest -p no:cacheprovider -q \
  trials/test_postgres_funding.py trials/test_joint_gift_restore.py
.venv/bin/python -B -m pytest -p no:cacheprovider -q trials/test_gift_settlement.py
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/test_acorn_boundary.py tests/test_gift*.py
~~~

The PostgreSQL 14 rehearsal covered mixed Cash and two Clear issuers,
competing workers, an ordinary wallet lease, an unrelated wallet, stale
dispatch, preflight rejection, journal loss, excessive grants and operator
recovery. The mints and relays were simulated. All wallet rows matched
before and after the mixed recovery.

### Joint recovery rehearsal on PostgreSQL 17.11

On 15 December 2026 all four PostgreSQL funding trials and both joint
restore trials passed locally with OakGate a0ec9dd and Acorn 0049de5.
The server and dump tools matched Beelink's PostgreSQL release. The trials
used disposable keys, synthetic wallets, simulated mints and an in-memory
relay. No production data, credentials or backup files were used.

Each joint test lost a mint response after the sender swap. With writers
stopped, it encrypted a custom PostgreSQL dump and backed up the encrypted
Acorn journal through SQLite's backup API. It restored the dump into a
second empty cluster with matching roles, opened a separate journal copy,
compared all public table contents and the audit sequence, and checked
runtime and worker grants. The simulated mints and relay retained their
external state across the restore.

| Lost response | Result after two reconciliation calls |
| --- | --- |
| First Cash transfer | Gift received 5 sats once. Both Clear transfers stayed approved and unstarted. |
| Final Clear transfer | Gift held 5 sats and 8 credits from each of two issuers. Earlier deliveries kept their event IDs and incurred no new debit. |

The wrong journal key was rejected. An older journal lacked the attempted
operation and could not release the giver's reservation. Another wallet
remained available. With the matched pair, only the missing recipient
refresh ran. The giver's remaining balances matched the quotes, wallet
rows and bindings stayed unchanged, and the card remained inactive.

For an operational restore, pause all writers before copying either store.
Keep the paired checksums, schema revision and key references together.
Protect the custody, journal and backup keys separately. Restore to an
isolated target first. Never replay an older pair over later payments.
These tests cover application recovery with simulated external state.
They do not exercise production backup automation or live mint recovery.

Before a live pilot, verify the same reservation checks on any Acorn
dependency update. Complete independent NFC verification,
authenticated approval, partial-batch review and credential activation.
See [gift lifecycle](062-gift-lifecycle.md) for checkout and disposition.
