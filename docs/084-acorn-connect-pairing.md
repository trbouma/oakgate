# 084 — Acorn Connect QR pairing with Taskwell

Phase 3 adds a way to request and confirm the permissions defined in
[083](083-acorn-connect.md). Pairing does not yet read or write records.
The current pilot supports the registered Taskwell backend only.

## Pair a wallet

1. Sign in separately to OakGate and Taskwell. In OakGate choose
   **Preferences → Connected apps → Pair with Taskwell**. Check the wallet
   fingerprint. Keep the invitation private.
2. In Taskwell choose **Connect Acorn**. Scan the QR or paste the invitation.
   Select 1, 7 or 30 days and choose **Request access**. An unused invitation
   expires in five minutes. A newer invitation supersedes older unused ones.
3. Select **Review request** in OakGate. Check the application origin, account
   reference and six digits against Taskwell. Deny a mismatch. Select only
   the permissions you want to grant and approve.
4. In the same Taskwell session, choose **Check approval** and **Finish pairing**.
   Complete both approval and confirmation within five minutes of the scan
   request. If the session is lost, deny or revoke the request in OakGate
   or wait for expiry and start over.
5. Reopen **Connected apps** to see the active grant. Sign-out leaves it
   in place. Use **Revoke access** in OakGate or **Disconnect Acorn** in
   Taskwell. If delivery is uncertain, check status before retrying.

## Pilot protocol

The QR contains only a version, fixed issuer and random 256-bit invitation.
Only its hash is stored. No network request is directed by QR contents.
Taskwell sends the invitation handle in an authenticated JSON POST to
`/api/acorn-connect/v1/taskwell`. Never log request bodies, credentials,
comparison codes or QR contents. The browser does not receive the app secret.

- **scan** atomically reserves the newest unexpired invitation, pins its
  wallet and owner and creates one consent request. Taskwell requests all
  six registered permissions. Approval can narrow them.
- **status** looks up the account's current request. Before redemption it
  also requires the initiating session reference. A lost response can be
  recovered with status. This read does not take the payment write lock.
- **finish** requires the same authenticated backend, account, session and
  request ID. The receipt is unique. An approval without a receipt cannot
  authorize a paired grant. Successful redemption makes the link durable.
- **disconnect** denies a pending request or revokes an approved or active
  one. A stale ID cannot disconnect a newer grant.

The existing OakGate store serializes mutations across workers. The pilot
limits invitations to 5 and approval attempts to 10 per owner per minute,
and authenticated backend calls to 30 per application account per minute.
Keep the reverse proxy's general rate and body-size controls in place.
No Keycloak flows, shared session cookies, wallet keys or payment APIs are
required for pairing.

## Deployment and rollback

1. Deploy the code with `OAKGATE_ACORN_PAIRING=false` and leave the Phase 2
   configuration unchanged. Back up the database. Rehearse the install on
   a restored copy first.
2. With the Phase 2 schema owner and intended runtime role, run once

   ```sh
   psql -v runtime=oakgate_runtime -f scripts/acorn-pairing.sql
   ```

   The script adds only invitations, pairings and receipts inside
   `acorn_connect`. No database-wide CREATE grant is needed. Check runtime
   SELECT and INSERT only. Include these tables in backups and protect the
   retained account references as private metadata.
3. Confirm the active Taskwell registration, all six permissions and explicit
   wallet resolution. Set `OAKGATE_ACORN_PAIRING=true` and recreate the app.
   The existing `OAKGATE_ACORN_CONNECT=true` is required. Follow Taskwell's
   hosted authentication guide for its independent switch.
4. To pause, disable Taskwell pairing then OakGate pairing and recreate the
   respective web containers. Keep the ledger and Phase 2 revocation UI.
   This does not revoke existing links. Do not downgrade to a version that
   cannot distinguish unredeemed approvals while any such requests exist.

## Rehearsal tests

Use only a disposable database per 083. After installing both optional
schemas, run the following with the sibling Taskwell hosted Poetry environment
installed. Without the hosted path the cross-repository test is skipped.

```sh
TASKWELL_HOSTED_TEST_DIR="$PWD/../taskwell/hosted" poetry run python -m pytest -q \
  tests/test_acorn_pairing.py tests/test_acorn_connect.py tests/test_acorn_boundary.py
```

For optional record storage, see [085 — Taskwell preferences and completed assignments](085-acorn-connect-records.md).
