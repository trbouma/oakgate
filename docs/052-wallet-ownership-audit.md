# 052 — Separating wallet access from sign-in

> **Historical proposal · Updated direction, 15 December 2026.**
> The same-wallet claim and rebinding sections below are superseded.
> [Redemption](059-claim-a-gift-card.md) transfers remaining balances into
> a new or existing personal Acorn. The gift stays unbound and is
> [retired after settlement](062-gift-lifecycle.md).

**Working audit · 14 December 2026 · OakGate dd4f558 · No production changes**

[Bearer Acorns](051-bearer-acorns.md) needs a wallet to exist before its
first login. The safest first step is to change how OakGate **finds** a
wallet. Leave every existing wallet, storage key and Acorn identity in place.

## Three identifiers with different jobs

| Identifier | Source today | Proposed meaning |
| --- | --- | --- |
| Account key | `identity_key(user)` hashes the issuer and subject pair | Which authenticated principal is this? Keep the algorithm unchanged. |
| Storage owner | `wallets.owner` currently equals the account key on ordinary creation | Which persistent set of wallet data should the operation use? Keep this stable for the wallet's lifetime. |
| Wallet ID | `CustodyStore.insert` hashes the Acorn npub | Which Acorn is expected by the card or terminal? Retain uniqueness and current comparisons. |

For example, login A currently opens wallet row A. Add an explicit binding
A → A. Later, a new bearer wallet B starts without a binding. Claiming adds
C → B after independent proof. A is unaffected. B keeps its wallet ID,
leases, payment history and credentials subject to explicit revocation.
The funder's login never points at B.

One new relation is enough **for lookup**. Give the account key a non-null
primary key and the owner a non-null unique constraint and reference to
`wallets.owner`. Enforce both directions in the database. Use a separate
lifecycle record for future unclaimed wallets so a missing link on an old
wallet can never make it claimable. Only a reviewed claim flow may add a
link to an existing bearer wallet. A binding establishes access to a hosted
wallet. It does not prove legal ownership or confer independent custody.

## What must remain stable

Fifteen tables in the PostgreSQL metadata have an owner column. Four of
them also carry a wallet ID. In addition, `CustodyStore.seal` embeds the owner
inside encrypted material. Changing a primary key and updating joins would
leave ciphertext bound to the previous owner. Avoid rewriting any of these
rows during backfill.

| Data | Keep intact |
| --- | --- |
| Custody and processing | `wallets`, `ecash_inboxes`, pending setup, relay material and leases |
| Payments and records | `incoming_payments`, `outgoing_payments`, `wallet_requests`, `record_capabilities`, retry and settlement state |
| NFC and terminals | `nfc_cards`, `nfc_pairings`, `pos_terminals`, `pos_receipts`, encrypted enrollment records and revocations |
| Discovery and preferences | `lightning_handles`, `user_preferences`, `user_social_preferences`, `user_display_preferences`, `user_currency_preferences` |

No Acorn key generation, wallet recovery, relay publication, fund transfer,
Keycloak account change, APK update or replacement card is needed to add
a binding for an existing wallet. Leave all user-key operations with Acorn.

## Where the code needs attention

A Python syntax-tree scan counted 49 direct calls to `identity_key` in 13
application modules. This counts call sites, not all affected workflows.

| Modules under app/ | Calls | Review |
| --- | ---: | --- |
| wallet_routes.py | 17 | Separate account rendering, setup, pending retry, preferences, transactions, records and downloads. |
| record_routes.py | 1 | Its account helper also supplies the owner to receive, scan and card record sharing. |
| send.py, payment_review.py, messages.py | 4 + 2 + 2 | Resolve the wallet before lookup, preparation, confirmation and retry. Preserve owner checks on every ticket. |
| pos_api.py, pos_records.py | 2 + 3 | Resolve operator management and holder actions. Preserve the independent terminal authentication path. |
| nfc_routes.py | 5 | Resolve the owner for pairing, PIN acknowledgment, listing, withdrawal and revocation. |
| recovery.py | 6 | Distinguish fresh same-principal checks from authority over the wallet being revealed. |
| nfc_login.py, nfc_cards.py | 4 + 1 | Verify the encrypted enrollment identity, its current binding, issuer, card owner and wallet ID. |
| auth.py, receive.py | 1 + 1 | Language and display currency can be needed before connection. Do not require a wallet to sign in. |

### Proposed access rules

- Derive the account key only from the validated session. Resolve it on
  the server to an optional owner and wallet status. Do not accept an owner
  from a form, a URL or a client assertion. Keep identity-only callers
  separate from wallet-required callers.
- Distinguish signed out, signed in without a wallet, pending setup, active
  and unavailable. Pending owners must be able to retry the same setup.
  A storage error or inconsistent link must block access and new creation.
  Never use a fallback equivalent to “no binding, therefore use account key”.
- Keep language and display currency accessible by account. Audit combined
  writes in `CustodyStore.save_handle` before splitting preference ownership.
  Address resolution and social identity lookup currently start from the
  wallet owner. Preserve reserved handles. If a claimant has pre-existing
  preferences or a handle conflict, defer claim until a deliberate policy
  resolves it. Do not publish a handle or change a payment destination as
  a side effect of linking.
- For recovery and NFC login enrollment, bind the transaction to the
  authenticated account, session and resolved wallet. Check the original
  issuer and subject again at callback and revalidate access when consuming
  the grant. Keep one-use, expiry and fresh authentication checks. Reject
  ambiguous old grants or let them expire before enabling new link types.
- Keep background processing, signed terminal operations and discovery
  working without a browser session. `ecash.py` polls active wallets and
  `POSStore._wallet` checks active status and wallet ID. These checks alone
  cannot decide what an unclaimed wallet may do. Define explicit policies
  for spending, receiving, disclosure and card login before enabling one.

## Recommended change sequence

1. **Characterize existing behavior without a schema change.** Add tests
   around active and pending users, signed-in users with preferences only,
   same subject at different issuers, account isolation, stale recovery
   grants and NFC enrollment. Introduce one internal lookup that initially
   produces exactly today's result. No bearer provisioning in this step.
2. **Build a migration rehearsal.** Use disposable copies or synthetic
   fixtures on both backends. Verify provenance of legacy rows before
   backfilling A → A. A hash alone cannot establish provenance. Stop on
   unknown owner formats, duplicates, or unexplained rows. Include pending
   wallets. Do not create links for preferences alone. Compare all original
   rows, including encrypted bytes, before and after.
3. **Deploy a compatible reader and writer together during maintenance.**
   Back up and test restore, pause writers and workers, migrate, validate,
   then reopen. Insert a normal wallet and its binding in one transaction
   before relay initialization. Connect, create and future claim must compete
   for the same unique account slot. Preserve pending retry semantics.
4. **Compare before switching.** While only legacy mappings exist, compare
   the old and new answers and count mismatches without logging identity,
   owner or wallet material. Require full coverage in both directions, zero
   discrepancies and restart checks. Cut over to explicit resolution only
   after those gates pass. Exercise a deliberately unequal mapping in tests
   because A → A alone cannot reveal a missed direct lookup.
5. **Gate bearer issuance separately.** No unbound or unequal live mappings
   until the recovery, privacy, claim concurrency and card rules in 051 pass.
   Rehearse interrupted operations, restore and rollback before real funds.

### Database compatibility is the main deployment constraint

SQLite's frozen baseline validator rejects unknown objects. PostgreSQL
checks the exact table set, revision and runtime grants. Its current init
command accepts only an empty target. An additive table alone can therefore
prevent startup or maintenance checks. Never run initialization on a populated
database.

Keep SQLite revision 0001 and its manifest frozen. Add explicit upgrade and
validation paths for both versioned and supported legacy databases. On
PostgreSQL, revision 0001 imports the current metadata. Freeze the original
definition before adding revision 0002 or a fresh install could create the
table twice. Extend the populated-database upgrade path, grants, schema
verification, SQLite-to-PostgreSQL import, backup checks and new-install
tests together. Verify foreign-key enforcement and import order on each
backend. Restrict binding changes to authorized operations.

**Rollback boundary.** Before any unequal link, prove that the prior code
can start against the restored schema with no intervening writes lost.
Keep the migration offline until that checkpoint. Once new payments have
occurred, never replace current journals with an older snapshot. Once a
wallet can have a different owner from its login, reverting to the old
lookup can strand it. Keep a compatible release available, stop new claims
and reconcile forward.

## Evidence and limitations

Two isolated experiments ran on disposable SQLite and PostgreSQL 14.20
databases. They used synthetic wallet material and an experimental relation
outside the normal migration runner. No live account, service or funds
were involved.

- A backfill for active and pending wallets left an account with only
  preferences unbound. Existing request lookup, incoming payment ownership,
  terminal listing and handle resolution still worked. Cross-owner ticket
  access and duplicate bindings were rejected. All 28 original application
  tables matched their starting row values after backfill and after removal.
- A separate trial inserted a synthetic wallet under a distinct owner.
  Direct account-key lookup missed it. Resolving through the link found
  the intended wallet. Existing rows remained intact. Removing that test
  link demonstrated why old code cannot recover the relationship on its own.

These were storage experiments, not proof of a supported upgrade, app restart
with the new schema, end-to-end claim, real payment or production rollback.

The selected unmodified regression suite had **206 passes and one failure**.
In `tests/test_preferences.py`, `test_real_adapter_detail_uses_filtered_records_only`
calls `backend.records({})` without the relay required by `records_page`.
The failure reproduced in isolation. Supplying the fixture relay in memory
made the test pass. Correct the fixture separately before comparing future
migration results. No application or test files were changed in this audit.
