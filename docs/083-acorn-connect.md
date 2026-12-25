# 083 — Acorn Connect application consent

Phase 2 implements OakGate's side of the
[Mainstay Acorn Connect contract](https://github.com/trbouma/mainstay/blob/main/docs/ACORN-CONNECT.md).
It is off by default. Taskwell is the intended first caller. Sharing a Keycloak
realm does not connect an account or grant access to records.

## What the holder controls

When enabled, **Preferences → Connected apps** shows requests, grants and
past decisions. Compare the registered HTTPS origin, account reference,
wallet fingerprint and six-digit code. Deny an unexpected request. Tick only
the operations to allow. Nothing is preselected. A request lasts five minutes.
The requester proposes 1, 7 or 30 days of access starting at approval.
Decline and request again if the duration is wrong.

| Record | Permissions available separately |
| --- | --- |
| Application preferences | `preferences.read`, `preferences.create`, `preferences.update` |
| Completed reports | `report.list` (metadata), `report.read`, `report.create` |

These records belong to one app and one pairwise account in the chosen Acorn.
They exclude personal records, general signing, key export, proofs, balances
and payments. Signing out leaves the grant on file. **Revoke access** stops
future authorization immediately. It cannot recall copies or delete records.
Reconnecting requires a fresh request. The same app and account on the same
Acorn resolve to the same collection.

## Operator setup

1. Back up PostgreSQL. Use revision `0006_timed_gifts` and explicit wallet
   bindings. Leave existing wallet resolution settings alone on other deployments.
   Install once as the schema owner, substituting the actual runtime role.
   This creates a separate schema without changing public tables or Alembic.

   ```sh
   psql -v runtime=oakgate_runtime -f scripts/acorn-connect.sql
   ```

2. Verify control of the application's origin out of band. Generate an
   independent random 32-byte secret in a secret manager. Provision its
   lowercase hex value only to the application backend and the registration
   prompt. Do not reuse a Keycloak client secret or wallet credentials.
   In an operator shell supply `OAKGATE_CONNECT_ADMIN_URL` as a secure
   `postgresql+psycopg` URL. Keep it out of the web service. For example,

   ```sh
   poetry run python -m app.acorn_connect_admin register taskwell \
     --name Taskwell --origin https://taskwell.safebox.dev \
     --permission preferences.read --permission preferences.create \
     --permission preferences.update --permission report.list \
     --permission report.read --permission report.create
   ```

   Only a digest is stored. Registration is insert-only. Duplicate IDs,
   origins and credentials are rejected. Verify the origin manually before
   registration. The CLI validates syntax and does not prove domain ownership.

3. Set `OAKGATE_ACORN_CONNECT=true` and recreate the OakGate web service.
   Verify the link and an empty list before introducing pairing. The wallet
   runtime can read the registry and append requests, decisions and revocations.
   A missing schema or incorrect table permissions suppress the feature.
   SQLite and legacy resolution remain unchanged.

4. To block an application, run
   `poetry run python -m app.acorn_connect_admin disable taskwell`.
   Disable is permanent in this pilot. Do not edit registry entries to transfer
   access. To withdraw the entire UI, set the flag false and recreate the
   service. This preserves outstanding grants. Revoke or disable separately.
   Include the consent ledger in backups. Before reopening after recovery,
   reconcile any revocations since the backup or keep access disabled.

## Integration boundary

Only the holder's GET and POST at `/account/connected-apps` are mounted.
There is no public request, pairing or record endpoint in Phase 2.
The page will stay empty until a trusted integration submits a request.

- A future one-time invitation handler must derive the owner and wallet ID
  from the authenticated invitation. Never pass through caller-selected wallet
  IDs. Bind the initiating session, verify the backend and rate-limit attempts.
  Use a stable, random, pairwise 32–64 character lowercase hex account reference.
  Keep application secrets, invitation values and record contents out of logs.
- `Connect.request_access` checks the registered credential, origin and scope
  ceiling. It returns a request ID and comparison code. Neither authorizes use.
  Only one pending or active link per app and wallet or app and account is
  permitted. Serialized database transactions and unique decisions prevent
  concurrent approvals. Pairing still needs atomic invitation reservation
  and one-time result delivery.
- `Connect.authorize` checks the issuer, app credential, origin, account, consent
  version, expiry, revocation, exact permission and current wallet binding.
  Treat any error as denial. Never cache the result. `Connect.disconnect` lets
  the backend relinquish its own approved grant and safely retry.
- A future gateway must require an active application session, reauthorize
  queued work before committing it, serialize collection writes and use the
  Acorn adapter. Filter metadata by type, enforce size and write quotas and
  preserve Acorn version and idempotency semantics. Never hold OakGate's
  database lock across relay calls. No Acorn records are read or written here.

## Rehearsal

Use a disposable PostgreSQL 17 database ending in `_test` prepared through
0006 with the optional schema above. Point `OAKGATE_TEST_CONNECT_URL` at
its runtime role and `OAKGATE_CONNECT_ADMIN_URL` at its owner on the same
database. Tests create synthetic wallets and grants. Discard the database
after testing. Never use a production or shared database.

```sh
poetry run python -m pytest -q tests/test_acorn_connect.py tests/test_acorn_boundary.py
```

For the optional QR pairing flow, see [084 — Acorn Connect QR pairing](084-acorn-connect-pairing.md).
