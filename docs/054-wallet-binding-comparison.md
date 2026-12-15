# Comparing wallet access (Phase 3)

When you sign in, OakGate still finds your wallet using the issuer and subject
of your account. Phase 3 checks whether the [new binding table](053-wallet-binding-migration.md)
points to that same wallet. A different answer cannot redirect you to another
wallet. Accounts without a wallet can still start setup.

This step does not change sign-in, move funds, enable card-only wallets or
allow claims. It requires no new database migration.

## What the comparison covers

On revision `0002_wallet_bindings`, OakGate checks once per request that
loads a valid user session. One read compares the existing wallet state with
the binding for the authenticated account. It reads no wallet payload and
writes nothing. The request waits up to one second for this diagnostic.
A timed-out database read may finish in the background. Earlier schemas
skip comparison.

This samples session traffic. It cannot prove that every account signed in,
or validate card-only requests that bypass the session. The full database
coverage check below also covers inactive accounts.

## Operator checks

After deploying the application through the usual `./refresh-app.sh` process,
run the following from the configured PostgreSQL Compose project.

```sh
docker compose exec -T app python -m app.postgres_migrations check-runtime
docker compose logs --since 15m app | grep wallet_binding_comparison
```

Require revision `0002_wallet_bindings` and a verified binding count.
The runtime check looks for missing and extra mappings in both directions.
For SQLite follow the [Phase 2 check-bindings instructions](053-wallet-binding-migration.md).

Use an approved test account to open an existing wallet and refresh it.
Check a separate unconnected account and, where available, a pending setup.
Repeat after an application restart and rerun the coverage check.

Each worker logs cumulative request counts on the first occurrence of each
outcome, every 100 comparisons and on every anomaly. Counters reset on restart.
Save the results before restarting. Do not add successive snapshots together.
The comparison logs omit account identifiers, wallet data and exception details.

| Counter | Meaning |
| --- | --- |
| active, pending | Both lookups agree for a wallet in this state. |
| unconnected | Neither lookup found a wallet for this account. |
| missing | The existing wallet has no binding for this account. |
| mismatch | The binding points to a different owner. |
| orphan | The binding points to the expected owner but no wallet exists. |
| error | Comparison failed, timed out or returned an unexpected wallet state. |

Require observed matches, complete database coverage and zero missing,
mismatch, orphan and error counts before considering a separate change to
wallet selection. Silence is insufficient evidence. If any check fails,
keep the existing resolver in place and investigate privately. Do not
automatically rewrite bindings or rerun the migration.

See the [ownership audit](052-wallet-ownership-audit.md) for the remaining work.
