# 075 — Revocable Allocations and Originator Reclamation

**18 December 2026 · Proposed design · No live revocation or return service**

The original funding wallet may end a revocable allocation at any time
while it remains a bearer gift. **Revocation stops new use immediately
when OakGate records the decision. Reclamation returns the remaining
value after settlement.** A completed purchase stands. A successful
redemption decision permanently ends the originator’s authority, even
while transfers to the recipient are still in progress.

[Gift lifecycle](062-gift-lifecycle.md) · [Gifts page](063-gifts.md) · [Two-way payment milestone](074-two-way-allocation-cards.md)

## A conditional gift

Alice issues Bob a card with 100 sats and 10 ImagineIF credits for a
week. Bob spends 40 sats and 3 credits. A friend adds 20 sats. Ignoring
fees, 80 sats and 7 credits remain.

- **Alice revokes first.** Bob can no longer spend, receive or redeem.
  Alice is owed 80 sats and 7 credits, including the friend's contribution.
  The friend receives no refund. The merchant keeps the earlier payment.
- **Bob redeems first.** Bob’s personal wallet is owed the entire
  remainder. Alice cannot recall any of it, even if only Cash has arrived.
- **Neither acts.** The original deadline triggers the same return to
  Alice. Spending part of the gift does not protect the remainder.

Bob can redeem immediately, without first making a purchase. Alice
decides whether to exercise her right under the conditions she communicated.
OakGate does not judge compliance. A revocable gift cannot enforce
conditions after redemption.

## Authority and disclosure

For new revocable gifts, bind the right to the stable
`gift_lifecycle.origin_wallet` and freeze the disclosed terms at funding
approval. Require an authenticated session authorized for that wallet.
A card tap, contributor payment, POS credential, email address or knowledge
of the gift ID grants no recall authority. The originator needs no physical
card, so a lost card can be disabled along with every copy.

Preserve earlier gifts under their original terms. Do not infer permission
from the presence of an origin wallet. Exclude personal wallets, ordinary
paired cards and drafts. Keep incomplete funding in its own recovery flow.
This proposal covers allocations that return to the originator. A
[campaign](068-gift-campaigns.md) promising proceeds to a charity or another
beneficiary cannot use this action to redirect them.

Show the rule before issuance, at handoff, on balance and redemption
screens, and before accepting an incoming payment. A bearer without a
phone needs the terms at handoff. Require a contributor to accept them
on the review screen, including the original deadline.

> The original giver can cancel this gift at any time before redemption.
> If it is cancelled or expires, the giver gets the unused balance,
> including any unspent part of your payment. Other contributors do
> not receive refunds.

## Revoke and reclaim

In **Gifts → Issued**, identify the allocation by its private label,
issuance reference, original amounts and deadline. Offer **Revoke and
reclaim** on eligible gifts. Show a separate confirmation.

> Stop this card and all copies now? This cannot be undone. Completed
> payments stand. Pending payments may change what you get back.
> OakGate will return the remainder to your original funding wallet
> after settlement, subject to the agreed fees.

Offer **Keep active** and **Confirm revocation**. Bind a short-lived,
single-use confirmation to the session, origin wallet, gift, policy and
credential generation. Recheck ownership and eligibility on submission.
Never accept a replacement destination. Record the time, authority,
decision reference and trigger. A retry returns the same result.

Show **Revoked · Settling payments**, **Returning**, then **Returned**
with verified net amounts and fees per asset. Use **Needs review** for
unresolved evidence and **Exhausted** for a verified empty gift. A failed
or late request against a closed gift cannot change its destination.
Use a generic unavailable message for other parties. Do not expose
bearer identity, live balances, transactions or redemption destination
to the giver. A return receipt may indirectly reveal how much was used.

## Which operation wins?

Serialize all decisions and reservations on the gift using database
time. A tap, registration, open review or pending confirmation does
not win a race. The first eligible decision committed under lock wins.

| State at the lock | Result |
| --- | --- |
| Active before expiry, including partially spent | Record the originator return decision, revoke every credential and invalidate outstanding challenges and reviews atomically. Reject new purchases, incoming payments and claims from that point. |
| Purchase or contribution already reserved | Freeze access now. Preserve the reservation for reconciliation. Do not sweep against a provisional balance. |
| Redemption already committed | Reject recall permanently. Complete delivery only to the winning personal wallet. |
| Deadline reached without an earlier decision | Expiry governs even if its worker is late. Queue one return to the originator. |
| Return already locked | Resume the existing obligation. Never create a second return or replace its trigger. |
| Fully spent or retired | No reclaimable funds. Verify settlement before closing an empty gift. Never reopen it. |

For an earlier reservation, stop a provably unsent operation where
possible. Honor confirmed purchases and their actual fees. Include
confirmed incoming transfers once, even if the evidence arrives after
revocation. Release proven failures. Keep unknown outcomes frozen. A
final purchase may consume everything, leaving a revocation record but
no transfer to make.

## Shared settlement and implementation boundary

Use the [same worker](062-gift-lifecycle.md#oakgate-background-worker)
for expiry and early return. Commit the access freeze and durable work
together. After reconciliation, compare the ledger with the Acorn’s
inventory, then record the final amounts. Preserve Cash and each Clear
mint and unit separately. Resume by the original operation reference,
verify each receipt independently and retire only when all obligations
are settled and the Acorn is empty. If a destination is unavailable or
fees exceed policy, keep the obligation for review. Never restore access.

Revision `0006_timed_gifts` requires a return timestamp at or after the
deadline. Its current decision path also waits for open reservations to
clear. Implementation needs a versioned policy, an explicit return
trigger and a durable freeze that can coexist with an unresolved
reservation. Preserve the original deadline. Do not backdate expiry or
mark funds returned just to disable a card. Update every authorization
path and recovery worker before enabling new terms.

## Acceptance checks before rollout

- Race revocation with immediate redemption, expiry, a second issuer
  request, POS checkout and incoming confirmation. Verify one decision,
  no stale authorization and no duplicate delivery.
- Test both directions of an interrupted transfer, including a last
  purchase that empties the gift. Verify the freeze survives restart.
- Settle Cash and two Clear issuers sharing a unit. Interrupt one leg,
  restore PostgreSQL and the Acorn journal together, and verify that
  confirmed legs stay final.
- Reject another account, a contributor, a copied card, a terminal and
  stale sessions. Check that ordinary wallets, prior terms and redeemed
  personal funds remain untouched.
