# 085 — Taskwell preferences and completed assignments

Phase 4 uses the [Phase 3 pairing](084-acorn-connect-pairing.md) to open a
private Taskwell collection in the holder's Acorn. The six existing permissions
are sufficient. No new login, payment authorization or wallet migration is
required. Signing in alone gives no access.

## User experience

After pairing, open **My Acorn** in hosted Taskwell. Save a reading size and
report order. Finish the garden exercise or choose a completed Markdown
report exported from local Taskwell. Review the content, then choose
**Save to Acorn**. Opening an assignment never submits it to a model.
Taskwell and OakGate handle plaintext during the request. Acorn encrypts
the collection on the home relay. Anyone with an exported copy retains it
after revocation.

## Gateway

The registered backend sends authenticated JSON POST requests to
`/api/acorn-connect/v1/taskwell/records`. Each request has an operation,
pairwise account and grant ID. Taskwell derives the account from its own
verified session. OakGate verifies the application credential, fixed origin,
consent version, original scope, selected permissions, receipt, active grant
and current wallet binding. Neither the wallet ID nor a relay URL is accepted
as input. Disable logging of headers and bodies on both services and proxies.

| Operation | Additional fields | Result |
| --- | --- | --- |
| preferences.read | None | Settings and version or null |
| preferences.create | size, order | Creation receipt |
| preferences.update | size, order, version | New version or conflict |
| report.create | title, markdown | Immutable report receipt |
| report.list | None | Report IDs only, containing the save time |
| report.read | record | One report or null |

Sizes are normal and large. Sort order is newest or oldest. Report titles
are limited to 240 characters. Acorn limits each serialized payload to 16 KiB
and each collection to 128 successful writes. New collections store each
record version in its own encrypted event. The 48 KiB limit applies to
the encrypted index's plaintext, including receipts. Existing snapshots
retain the 48 KiB combined limit until explicitly migrated. Updating
OakGate does not migrate them. A retry after a lost acknowledgement can
reuse a staged record and publish just the missing index.
Use only reviewed reports. Pattern checks cannot recognize every secret.

## Consistency and recovery

One OakGate deployment sharing a single PostgreSQL database must be the
only writer for this application collection. A transaction-scoped advisory
lock serializes each collection across processes. A busy writer returns
429. The global wallet write lock is used only for short marker changes.
Authorization is checked again after lock acquisition, before publishing
and before releasing results. Revocation cannot recall an in-flight relay
publication. Redis sessions and the consent ledger never contain report text.

A deterministic key covers the stable collection and exact operation,
including content and expected version. The optional PostgreSQL table
stores only a collection fingerprint, request fingerprint and start time.
Acorn's receipt is authoritative. Identical saves return the original result
even after re-pairing with the same wallet and account. Distinct revisions
are separate reports. Stale preference updates return 409.

A missing acknowledgement can return 202. Preserve the original input
and retry it unchanged. A later write first reconciles the prior receipt.
If no receipt is visible, different writes stop until the original operation
is reconciled. Do not clear a marker or repeat a payment to resolve it.
The browser keeps a retry in memory only. If the tab is lost, use the same
original file, title and content. Investigate unavailable originals or
missing relay history before resuming writes. Back up the ledger alongside
the pending markers. Protect and back up the authoritative relay separately.

## Rollout

1. Leave both new flags false. Verify Phase 3 pairing and the existing
   registration. Back up PostgreSQL and rehearse on a restored copy.
2. Run once as the owner of the existing acorn_connect schema, with the
   actual runtime role. No database-wide CREATE grant is required.

   ```sh
   psql -v runtime=oakgate_runtime -f scripts/acorn-records.sql
   ```

3. Verify SELECT, INSERT and DELETE on pending_writes only. No UPDATE or
   TRUNCATE is needed. Enable `OAKGATE_ACORN_RECORDS=true` and recreate the
   web app with Acorn Connect and pairing still enabled. Then enable
   `TASKWELL_ACORN_RECORDS=true` on hosted Taskwell.
4. Test with a dedicated account. Confirm settings and a report survive
   sign-out and a new session. Verify revocation and ordinary wallet use.
   To pause, turn off Taskwell records then OakGate records. Preserve the
   tables, Acorn records, pairing and revocation UI.

For isolated tests use the disposable database settings from 083 and 084,
install all three optional schemas and run the following. The cross-app test
uses synthetic identities, the installed Acorn library and an in-memory relay.

```sh
TASKWELL_HOSTED_TEST_DIR="$PWD/../taskwell/hosted" poetry run python -m pytest -q \
  tests/test_acorn_records.py tests/test_acorn_pairing.py tests/test_acorn_boundary.py
```
