# 051 — Bearer Acorns: Identity-Optional Wallet Issuance and Claiming

**14 December 2026 · Design proposal · No implementation or live issuance**

A wallet holder gives someone a card funded with 10,000 sats and 50 units
of a particular community credit. The recipient takes the card to a participating
checkout, checks each balance and pays without a phone or a login. Months
later they decide to use OakGate online. They sign in and claim **the same
Acorn**, with its remaining funds, keys and history intact.

The card grants limited spending authority. The provider holds the Acorn.
The recipient can choose whether to link a login. These are three separate
relationships, following [decision 050](050-web-first-native-capabilities.md).

## What the holder gets

| Task | Before claim | After claim |
| --- | --- | --- |
| Check balances and pay at an online POS | Tap the active card | Use a replacement card after enrollment |
| Receive more funds | Proposed through an enabled payment address or card lookup, subject to limits | Normal wallet receiving |
| Use the full web wallet, see history or manage cards | Unavailable | Sign in to the linked account |
| Reveal recovery information | Unavailable | Existing fresh authentication and disclosure rules apply |
| Present records or sign in with a card | Disabled | Separate enrollment and authorization rules apply |

**Identity-optional means the recipient need not register to spend.** The
provider knows the funding source and can observe wallet activity. A reader
can correlate repeated taps. A payment address or public key may also link
transactions. Claiming associates an account with a wallet that already has
history. Explain this before claim, including that earlier spending might
belong to a previous holder. Do not publish a new identity association or
expose personal details to the funder.

An inexpensive NFC tag holds a copyable credential. Balances live in the
hosted Acorn. A copied credential may spend the same balance, even if the
original is still in the holder's pocket. The service must be online.
See [card trust and loss](029-nfc-card-trust.md).

## A proposed handoff

1. **Choose a gift.** The signed-in funder selects Create gift card in the
   wallet. Show separate rows for Cash in sats and each Clear mint and unit,
   the total cost including fees, limits, expiry and loss terms. Obtain
   explicit approval for those amounts. Never convert a missing asset into
   another one. The funder retains their own wallet.
2. **Prepare an independent Acorn.** Allocate a new opaque custody owner and
   create an Acorn through the existing adapter. Persist pending material
   before relay setup. Establish the receipt handle and confirm relay
   initialization. Neither the funder nor the terminal receives the new
   wallet's recovery material or a management session.
3. **Write and verify an inactive card.** For the first pilot, use the
   [Android POS writer](047-android-pos-nfc-milestone.md) with a separate
   gift issuance request. Show the same terminal and request on both screens.
   Never pair the new card to the funder's own wallet. Confirm overwrite,
   write and read back. Verification alone must leave spending disabled.
4. **Fund and activate.** Transfer the approved assets into the new Acorn.
   Confirm receipt of every leg before enabling the card. Record activation
   and close the issuance authority together. Only then display **Ready to
   give**. Supply any sealed claim material separately. The funder keeps
   their payment receipt, with no special right to inspect balances, reclaim
   funds, revoke the card, claim the wallet or follow later spending.
5. **Spend without registration.** A participating POS displays the merchant,
   asset and amount. A tap authorizes the specific receipt under the published
   limits. Preserve existing server checks and duplicate protections. Offer
   balance lookup separately. A successful read alone is never a settlement
   receipt.
6. **Claim only if desired.** Let the recipient start from a browser or an
   app. Explain custody, history and replacement of the spending credential.
   Verify the claim, link the existing wallet and retire the old card as
   described below. The account can now manage the wallet online.

A wallet-only writer would remove the need for a separate POS terminal at
issuance. That requires a new wallet capability. The current
[wallet pilot](049-android-wallet-nfc-milestone.md) reads recipients.
The funded holder needs neither app to pay.

## The main design problem is transferring exclusive control

Removing the funder's server permissions cannot erase a copy of a card or
secret. A person who prepares an ordinary tag can keep a copy before giving
it away. A printed PIN shown to that person does not fix this. **Do not
promise exclusive possession with the current cards.**

For a supervised pilot, separate the spending credential from a high-entropy,
single-use claim secret delivered under a sealed cover by a trusted issuer.
Bind a non-secret pack reference to the gift at issuance. Store only a
verifier for the secret. Keep it out of the tag, funder's UI, terminal
responses, URLs, analytics and logs. Require the recipient to check the seal.
A sealed pack adds trust in its producer and distribution. A retained copy
of the spending credential can still spend before claim.

For a browser without NFC, consider a participating POS that attests a fresh
tap to a short-lived browser challenge. Enter the separate secret only at
the wallet's trusted site. A POS must never select the account that claims
the wallet. Require an equivalent proof on every client.

**Open decision for unrestricted person-to-person gifts.** If the giver
controls every credential at handoff, the service cannot distinguish that
giver from the recipient. Evaluate recipient-controlled activation, private
reissuance at a trusted terminal or stronger card hardware before promising
this model beyond low-value trials. Passing on the plastic without the claim
material transfers the ability to spend but leaves the claim right elsewhere.

## What needs to change in OakGate

### Separate custody ownership from sign-in

Today `identity_key` in `app/custody.py` hashes the Keycloak issuer and
subject. Many routes use that result directly as the wallet owner. The owner
is also checked inside encrypted data. The separate `wallet_id` derives from
the Acorn public identity. Changing a database owner field during claim would
break these relationships.

Keep the existing storage owner stable for the life of an Acorn. Treat it as
an internal reference. Use a generated, collision-checked value in a distinct
namespace for a new bearer wallet. Do not create a dummy Keycloak user.

| Proposed data | Purpose and constraints |
| --- | --- |
| Account binding | Map the authenticated issuer/subject key to a custody owner. Enforce one account per wallet and one wallet per account for the pilot. An unclaimed wallet has no binding. |
| Gift issuance | Keep an opaque issuance ID, funder, destination owner, approved terms, terminal, card reference, expiry and progress. The funder may see issuance status and their own receipt only. |
| Funding legs | One durable row per issuance and asset, with amount, fees, request reference, delivery evidence and reconciliation state. Enforce uniqueness across retries. |
| Card policy | Record allowed operations, limits and activation state against a specific wallet and credential. Track suspension and revocation separately from custody setup. |
| Claim grant | Bind the verifier, expiry, attempt limits, credential generation and consumption state to this wallet. Keep administrative audit events free of secrets. |

Backfill explicit bindings for existing connected and pending wallets without
rewriting owner keys, encrypted envelopes, journals, handles or active cards.
Check account preferences created before wallet connection for conflicts.
Use one resolver for authenticated wallet access. A missing binding must
lead to onboarding or claim, never automatic access to an arbitrary owner.
Keep the original issuer and subject checks for authentication. Recheck the
binding during sensitive operations. Prevent ordinary create/connect from
racing a claim.

### First dependency audit

Start with `app/custody.py` and inventory callers of `identity_key`. Classify
each use as **authenticate a person**, **find a wallet** or **check both**.
For example, the recovery callback must compare the original login identity
and separately verify the resolved wallet. A blanket substitution would
risk accepting a different login. Test that an authenticated user with no
binding cannot access an unclaimed wallet by supplying its identifier.

For the first trial, disable unsolicited top-ups and public recipient lookup
for bearer wallets. Confirm the funding path can still address the intended
Acorn internally. Reserve limits per wallet across all terminals and pending
debits, including fees. A second tap must see the first reservation even
while settlement is pending. Keep each Clear mint and unit separate.

### Change map for the first engineering review

| Area | Existing behavior to reuse | Enhancement to investigate |
| --- | --- | --- |
| Custody and account routes | `app/custody.py`, `app/wallets.py`, `app/wallet_routes.py` support pending initialization and retry | Extract provisioning independent of the session. Audit every direct `identity_key` call, including preferences, payments, records, messages, POS, NFC login and recovery. Test both database backends. |
| Receiving and discovery | `app/ecash.py` polls active wallets without browser sessions. Wallet initialization reserves a default handle. | Separate internal funding from public discovery. Check whether active but unissued wallets can receive unsolicited funds. Apply the policy at discovery and resolution, and reconcile arrivals even when spending is blocked. |
| Funding | `app/send.py`, `app/payment_store.py` and Acorn already manage transfers and uncertain outcomes | Add an issuance coordinator over existing payment operations. Prove same-home Cash and Clear delivery to an unbound wallet and determine which receipt identifiers survive restart. |
| Card issuance | `CardStore.verify` in `app/nfc_cards.py` currently activates the card on matching read-back | Add a distinct verified-but-inactive gift path. Preserve normal pairing and PIN behavior. Scope terminal authority to one issuance. Reject gift credentials at ordinary pairing and login endpoints. |
| Spending | `app/pos_card_payment.py` uses a merchant receipt, reserves attempts and rechecks card authority | Check gift policy at final authorization as well as lookup. Cover balance, recipient resolution, debit, records and federated routes. Deny unsupported purposes and remote terminals during the first pilot. |
| Claim and recovery | `app/recovery.py` currently compares the login-derived owner at several stages | Bind fresh authentication to the same subject, session and resolved owner. Invalidate stale approvals on claim. Preserve the [separate recovery disclosure checks](016-recovery-disclosure.md). |
| User interfaces | POS already writes and verifies. Wallet and browser support review. | Add funder review, interrupted issuance status, clear handoff instructions and a browser claim flow. Check whether existing POS messages can express the inactive state before changing the APK. |

Keep user-key operations, transfers, proof handling, wallet identity and
authoritative history in Acorn through `app/wallets.py`. Use Stroma for Nostr
through the established boundaries. If receipt evidence or an idempotent
operation is missing, specify the missing Acorn method first. No parallel
balance ledger or client-side wallet key is needed.

## Failure and recovery rules

Keep custody readiness, gift progress, card validity and account binding
separate. A wallet may be active for receiving while a gift is still blocked.

| Interruption | Required result |
| --- | --- |
| Duplicate request or relay timeout | Resume the existing issuance and Acorn setup. Never generate another funded wallet for the same confirmation. |
| Write interrupted or wrong card read back | Do not fund. Verify again or revoke the unfinished credential before replacement. |
| Cash arrives and Clear fails | Keep the card inactive. Reconcile each leg independently. Retry only a provably unsent leg with valid approval. Never resend the Cash. |
| Delivery uncertain or fees change | Hold for reconciliation or fresh approval. A submitted transfer is insufficient evidence of receipt. Show which amount is unresolved. |
| Card lost after funding but before handoff | Freeze the old credential and use a controlled replacement process. A replacement must reference the same funded wallet. |
| Activation succeeds but the response is lost | Return the committed outcome on retry. No second activation, transfer or funder cancellation. |
| Card lost or expired after handoff | Without an independently verified recovery method the balance may be inaccessible. Publish expiry, replacement, dispute and unclaimed-funds terms before accepting real value. |

Do not treat multiple transfers as one database transaction. Use stable
operation references and reconcile against Acorn. Before any confirmed
funding, cancellation can invalidate the unused card and claim grant. After
a transfer may have started, block cancellation until reconciled. A refund
requires a separately authorized, recorded transfer under an agreed policy.
Test restoration from backup without reviving revoked cards or consumed claims.

## Claim the existing wallet exactly once

1. Require fresh Keycloak authentication, explicit custody acceptance and
   a session-bound request. If the account already has a wallet or setup in
   progress, stop before consuming a claim. Never replace or silently merge it.
2. Check the active card, separate claim proof, expiry and attempt limits.
   Give generic failures. Never let a balance check, card PIN, funding
   receipt or knowledge of a wallet handle grant a claim.
3. Serialize claim against debits, replacement and other claims. Block new
   debits while resolving in-flight operations. Defer claim if an outcome
   is uncertain. Recheck the binding, card generation and claim grant under
   lock. Enforce both uniqueness constraints in the database.
4. In one transaction link the account, consume the grant, invalidate other
   claim sessions and revoke all pre-claim spending credentials. Failures
   must leave no partial binding. A repeated completion returns the existing
   result only to the successful claimant.
5. Show the same Acorn and remaining balances. Offer a new card through the
   normal issuance flow. Do not enable card login automatically. Confirm the
   old card and any copy fail and the funder has no management access.

Claiming preserves provider custody. Independent restoration and
[Go Independent](004-go-independent.md) remain separate work.

## Suggested delivery order

1. **Read-only dependency audit.** Trace every login-to-owner lookup, active
   wallet worker and card authority check. Add characterization tests for
   existing personal wallets, including pending setup, recovery, card login
   and payment retry. Prove a migration and rollback on SQLite and PostgreSQL.
2. **Synthetic single-asset trial.** Use an isolated home, one trusted POS,
   test assets and a disposable tag. Demonstrate creation without a login,
   duplicate-safe funding, verified activation, card-only balance and one
   receipt-bound payment. Check that a second terminal cannot overspend.
3. **Claim and continuity trial.** Race two claimants and a debit. Verify a
   single winner, stable wallet identity, preserved history, account conflict
   handling, rejection of copied old cards and no funder access. Exercise
   browser claim without NFC, loss, expiration and backup restoration.
4. **Multi-asset trial.** Add Clear by exact mint and unit. Interrupt every
   transfer boundary, including a partial Cash and Clear gift. Verify no
   duplicate delivery, silent conversion or inaccessible untracked balance.
5. **Pilot decision.** Set value and velocity limits, costs, distribution
   model, loss and refund policy, privacy notices and operator responsibilities.
   Review applicable local obligations before a real-value pilot. Defer
   unsupervised issuance, cross-home use and multiple wallets per login until
   their trust and recovery models have been reviewed.

The first decision is **who can privately deliver a claim credential the
giver never sees**. The first engineering task is to trace and test owner
resolution without changing existing wallet access. Both can proceed before
any funds move.
