# Gift acceptance, expiry and return of unused funds

**062 · 15 December 2026 · Preferred design · No live worker or transfers**

Alice gives out ten cards at a community event. Each carries 1,000 sats
and 20 Red credits. Six people spend or redeem in time. After 30 days
the four unused cards stop working. With zero fees Alice receives 4,000
sats and 80 Red credits. She cannot withdraw value from the other six.

## The promise on the card

At [creation](061-android-create-gift-card.md) offer **Return if unused**
(7, 30 or 90 days, proposed default 30) or **Never return**. Show the
policy before funding. Freeze it on activation. Compute an absolute UTC
deadline from the activation instant using 24-hour days. Store the exact
instant and display it with time zone at handoff and checkout. A permanent
gift has no deadline. The unfunded draft deadline is separate.

Give Alice a printable or handwritten handoff summary with the original
amounts, participating checkout instructions, deadline and copy risk.
No credential or private label belongs on the summary.

> Use this card to pay or redeem it before the date shown. Checking the
> balance doesn't count. One successful purchase keeps the entire remaining
> gift available. Anyone with a copy can use it first.

| Event | Effect on the whole gift |
| --- | --- |
| Balance inquiry, tap, sign-in, declined payment or abandoned review | No acceptance. The original deadline stands. |
| First confirmed purchase of any asset | Permanently accepted. All remaining assets stay available to the bearer, even after the original deadline. |
| First committed redemption | Permanently accepted. Lock all remaining assets to the winning personal wallet. |
| Unused at the deadline | Refuse further use. Return to the original funding Acorn only. |
| Already accepted but idle for months | No return. Inactivity never resets or creates a deadline. |

There is no discretionary recall. Restrict incoming transfers and top-ups
during the pilot. Unexpected deposits require investigation before sweeping
or closing. Never silently award unrelated value to the giver.

## One decision under contention

Store the original funder and stable wallet identity, immutable policy,
activation and deadline, first acceptance, current credential generation,
open debit reservations and one terminal disposition per gift. Use a unique
gift constraint for **redeem** or **return** with a fixed destination.
Acceptance from a purchase is durable even if its payment is later refunded.
It does not itself choose a redemption destination.

1. Serialize authorization, debit reservation, redemption and expiry on
   the gift. Check authoritative server time under lock on every new
   operation. At or after the deadline refuse new spending and redemption
   of an unaccepted gift even if the worker is down. Balance requests may
   show an expired notice without exposing balances.
2. If an authorized purchase reserved funds before the deadline, fence new
   activity at expiry and reconcile it first. A confirmed purchase wins
   even if confirmation arrives late. Restore accepted bearer use. If all
   attempts definitively failed, proceed with return. Uncertainty stays
   blocked for review. A review screen by itself is never a reservation.
3. For [redemption](059-claim-a-gift-card.md) use the confirmed personal
   destination. For expiry use the original funding wallet. Commit the
   disposition, permanent credential revocation, invalidation of challenges
   and durable transfer work together. Never do external I/O under the
   database lock. If the destination is unavailable, retain the obligation
   and block disbursement for review. A replacement login is insufficient.

## OakGate background worker

The worker runs without either phone. Scan indexed deadlines and due
reconciliation jobs in bounded batches, for example every minute and at
startup. Claim work with short leases and fencing tokens. Recheck eligibility
inside the transaction. Restarting or running two workers must converge
on the same disposition. Expired leases permit reconciliation, never blind
resubmission. Track overdue jobs, unresolved amounts and oldest review
age without logging credentials or wallet material.

Use the same delivery process for redemption and return.

1. Confirm the source inventory, outstanding receipts and reservations.
   Preserve Cash in sats and each Clear mint and exact unit separately.
   Compare against the approved plan and known spending. Pause on discrepancies.
2. Persist an intent per disposition and asset with a unique reference,
   gross amount, fees, expected net amount and destination. Disclose return
   fees and who pays at issuance. Require a valid fee policy and supported
   return route for every asset before offering a returnable gift. Block
   unsupported combinations, uneconomic amounts or excess fees for review.
3. Use Acorn through OakGate's wallet adapter. Record submission evidence
   and independently verify receipt for the intended asset and destination.
   A relay acknowledgment, source debit or balance change alone is insufficient.
   If the outcome is unknown, reconcile by reference. Retry only a proven
   unsent operation. Never replay a confirmed leg to repair a different leg.
4. If Cash arrives and Clear stalls, show per-asset progress to the party
   receiving the transfer. Keep the gift frozen and preserve all evidence.
   Recover from durable records after a crash. Never reactivate the bearer
   credential, change the destination or pay both parties.
5. Once every leg is confirmed, verify zero residual balances, no pending
   receipts, liabilities or unsettled transfers. Record the final receipt
   and retirement exactly once. Notify the receiving account through
   [Gifts](063-gifts.md). Keep the giver's view of redemption private.

## What “burn” means

Retire the empty gift Acorn permanently. Disable every credential, remove
ordinary access and polling, and retain a durable closure record so backup
recovery cannot revive the gift. Preserve the minimum evidence needed for
settlement, revocation, audit and late-delivery recovery. Quarantine late
arrivals for controlled review without reopening bearer access.

Key destruction is a separate decision. Retain recoverability until late
payments, encrypted relay records, backups and retention requirements have
been addressed. Deleting a custody row cannot prove all copies disappeared.
Never destroy keys as an expiry action.

## Work toward a pilot

- Start with the offline decision tests in `tests/test_gift_lifecycle.py`.
  These model policy only. They exercise no database locking or transfers.
- Revision 0004 covers preparation. Design additive lifecycle, reservation,
  disposition and transfer records with restricted grants before activating
  unbound wallets. Rehearse concurrent claims, checkout and expiry with
  separate PostgreSQL sessions and restore from backup.
- The current adapter in `app/wallets.py` passes a nonce and fee quote to
  `send_ecash_transfer`. Its `send_clear_transfer` call specifies mint and
  unit without a caller nonce. Neither call alone proves safe retries.
  Verify transferability, fees, exact-balance sweeps, independent delivery
  evidence and recovery after lost responses on controlled test assets.
  Extend Acorn if required. Never infer settlement from a successful send.
- Exercise worker outages, two workers, stale leases, destination changes,
  failed and delayed payments, partial delivery, late deposits and repeated
  retirement. Keep live funding disabled until recovery is demonstrated.
