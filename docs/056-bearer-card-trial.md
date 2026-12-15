# Bearer card trial (Phase 5)

Imagine giving someone a card with 1,000 sats. They spend 250 at a checkout
and have 750 left. They can do that without signing in. The person who
bought the gift keeps their own wallet.

This is an **offline experiment with simulated funds**. OakGate does not
yet offer gift cards. The trial cannot charge your wallet, write a physical
tag or create a wallet on your server.

## Why a gift needs a separate issuance process

With an ordinary OakGate card, successful read-back activates a credential
for an existing wallet. A gift needs its own Acorn. A successful read-back
only proves that the expected credential was returned. The card must stay
inactive until the new Acorn has received the approved amount.

| Step | What the trial checks |
| --- | --- |
| Approve | A stable request refers to one amount and one issuing terminal. |
| Prepare | A new opaque owner receives encrypted pending Acorn material. Retry preserves the same keys. |
| Verify | The issuing terminal reads back the expected card. No spending is allowed. |
| Submit | Debit the simulated funder once. Block cancellation and duplicate funding. |
| Confirm and activate | Require separate delivery evidence for the full amount. A late delivery remains blocked for review. |
| Spend | Reserve the amount against a specific checkout receipt. Pending reservations reduce the available balance across terminals. |

The trial has one synthetic funder with 10,000 test sats and one merchant
with local test terminals. It uses OakGate's Acorn adapter for local wallet
preparation, encrypted custody, the OGC2 card encoder and the existing
card balance authorization checks. It simulates relay initialization,
tag write and read-back, delivery, balances and payment settlement. The
trial journal cannot establish a real Acorn balance or payment history.

## Run locally

From the OakGate checkout with its project dependencies installed, run

```sh
.venv/bin/python -m trials.bearer
.venv/bin/python -m pytest -q tests/test_bearer_trial.py tests/test_acorn_boundary.py
```

The demo prints 1,000 test sats after activation and 750 after payment.
It uses a new temporary SQLite directory, custody key and issuer identity
each time. Closing the demo discards the entire trial. Never fund a trial
wallet or copy a trial database into an installation.

The code lives outside the application image. It adds no server route,
migration, background task, feature flag or Android change. Keep production
on [explicit resolution](055-wallet-resolution.md). The scratch database
uses the unversioned SQLite bootstrap and trial-only tables and trigger.
It does not change the production requirement that every wallet be bound.

## What remains before a pilot

1. Design a versioned schema that distinguishes intentionally unbound
   bearer wallets from a personal wallet with a broken binding. Keep
   existing keys, bindings and payment journals unchanged. Test migration,
   restart and recovery on both SQLite and PostgreSQL.
2. Restrict bearer wallets to allowed card operations. Exclude them from
   public discovery, automatic receiving, record sharing and login.
   Test the actual Android writer and a disposable tag on an isolated home.
3. Replace simulated transfers with test-asset Acorn receipts, including
   fees, independent confirmation, uncertain delivery and reconciliation
   after a restart. Test revocation, loss and replacement before real funds.
4. Decide how to deliver a separate private claim credential. A copyable
   NFC tag cannot prove exclusive possession. Agree on limits, expiry,
   refunds and custody terms. Clear credits and claiming remain separate work.

See the [bearer Acorn proposal](051-bearer-acorns.md) for privacy,
handoff and claim considerations.
