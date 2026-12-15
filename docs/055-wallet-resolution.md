# Resolving wallet access (Phase 4)

OakGate can now use an explicit link between a sign-in account and its
wallet. This prepares for a future in which a wallet can exist before its
holder signs in. This release still requires every existing wallet to have
its original account. It does not issue bearer wallets or transfer ownership.

## What changes for a wallet holder

You keep your existing sign-in, balance, records and cards. There is no need
to reconnect an Acorn or enter a recovery phrase. If OakGate cannot verify
your wallet link, it temporarily blocks access. You can still sign out.
Contact the operator if that happens. Do not create a replacement wallet.

## How the lookup works

The operator selects a mode with `OAKGATE_WALLET_RESOLUTION`.

- **compare** is the default. [Phase 3](054-wallet-binding-comparison.md)
  continues to compare results while the original lookup decides access.
- **explicit** requires revision `0002_wallet_bindings` and complete coverage
  at startup. Each authenticated wallet request reads the binding by the
  account key derived from the trusted issuer and subject. It checks the
  reverse link and wallet state in the same database snapshot. Only the
  original one-to-one mapping is permitted. Unknown modes prevent startup
  when custody is configured.

The resolved owner is attached to a request-local copy of the authenticated
user. It is never taken from a form, an identity claim or a stored session.
Wallet operations must pass that user directly to `resolve_wallet_owner`.
Copying it into a plain dictionary loses the request's resolution.
Language and display currency remain account preferences.

A new account with neither a binding nor a wallet can start setup.
Creation inserts the wallet and binding together. Pending wallets retain
their retry path. A missing link for an existing wallet, an unequal link or
a failed database read blocks access without automatic repair.

Recovery and NFC activation check the current session and fresh sign-in
against the same account and wallet. Card enrollment and card login also
resolve the account inside the card transaction. Existing card payment
authorizations and background jobs use their stored wallet identifiers.

## Operator rollout

1. Save the [Phase 3 comparison results](054-wallet-binding-comparison.md)
   before replacing the container. Keep `compare` selected and deploy the
   application with `./refresh-app.sh`. No schema upgrade is required.
2. Recheck existing wallet access and comparison logs after the restart.
   Require observed matches, zero anomalies and complete database coverage.
   Confirm a current, restorable backup. Stop here if evidence is incomplete.
3. During a planned cutover, set `OAKGATE_WALLET_RESOLUTION=explicit` in
   the operator's local Compose environment and run `./refresh-app.sh`
   again. A container restart alone does not reload environment changes.
4. Check the running app from the configured PostgreSQL Compose project.

```sh
docker compose ps app
docker compose exec -T app python -m app.postgres_migrations check-runtime
docker compose logs --since 15m app | grep wallet_resolution
```

Require a healthy app, revision 0002, the expected binding count and
`wallet_resolution explicit ready`. Investigate any
`wallet_resolution explicit unavailable` event privately. Phase 3 counters
stop in explicit mode. For SQLite use the
[SQLite coverage check](053-wallet-binding-migration.md).

With approved test accounts, check an existing session and a fresh sign-in,
balances, records, NFC login and the payment review screen without submitting
a payment. Verify that a different account cannot see the wallet. Check
pending setup with a fixture if available. Repeat after restart.

## Rollback boundary

If the application change causes problems and coverage still verifies,
restore `compare` and recreate the app using the same refresh procedure.
If coverage fails or ownership is uncertain, pause affected access and
investigate before switching modes. Never restore a stale payment database
or rewrite links to suppress an alert. Reverting to account-derived lookup
will no longer be safe once unequal bindings are allowed in a future phase.
