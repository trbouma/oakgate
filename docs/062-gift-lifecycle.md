# Gift commitment, expiry, return and retirement

**062 · 15 December 2026 · Preferred design · No live worker or transfers**

Alice gives out ten cards at a community event. Each carries 1,000 sats
and 20 Red credits. Six people spend or redeem in time. After 30 days
the four unused cards stop working. With zero fees Alice receives 4,000
sats and 80 Red credits. She cannot withdraw value from the other six.

## What commits the gift

**The bearer must complete a positive financial transaction to commit
the gift.** Acceptance and commitment mean the same thing here. Activation
starts the clock. The giver funding the card does not count as a transaction
by the bearer.

- **Pay anonymously.** One confirmed purchase of at least one sat or one
  unit of a Clear credit commits the entire gift. No registration or
  further purchase is required. The normal payment and fee rules apply.
- **Redeem into a personal wallet.** The first confirmed transfer of
  positive net value into the winning wallet commits the gift. Signing
  up, choosing a destination or reviewing a redemption does not count.

Under the current policy, commitment is irreversible. All remaining
Cash and Clear credits stay with the bearer indefinitely, even if the
card is never claimed. Dormancy,
a later declined payment or a refund cannot restore the giver's right
to a return. A gift with no deadline can remain unused indefinitely
without becoming committed.

## Donor attribution and bearer privacy

OakGate records the original donor internally. At preparation,
`bearer_provisions.funder` identifies the funding account. At approval,
`gift_lifecycle.origin_wallet` records the stable wallet ID. Preserve
that association through commitment and settlement so a login change
cannot redirect a return. Never infer the donor from a card serial
number, a current email address or the person presenting the card.

Attribution grants no ongoing control over the gift. The donor can finish
issuance and receive receipts for their own transfers. Defer individual
post-handoff tracking, including the accepted-gifts list proposed in
[063](063-gifts.md). Keep bearer activity, identity and the destination
of a claim private. [Gift campaigns](068-gift-campaigns.md) describe a
possible aggregate view for donors distributing thousands of cards.

## Recycling a physical card

A writable NFC card carries a credential. The gift Acorn holds the value.
A person reusing a card decides whether to replace its contents, even
when the previous credential might control funds. Warn that overwriting
can destroy the only means of access. Require explicit confirmation.
There is no separate unpairing process or balance lookup to authorize
a physical overwrite. The [Android writer](067-android-gift-nfc.md)
checks the same card and contents on the confirmation tap.

Distinguish three operations.

- **Reuse the card for a different gift.** Replace the NFC records.
  Leave the old Acorn, its deadline and any copies of its credential
  subject to their original rules. Neither acceptance nor a refund follows
  from writing the card.
- **Replace an unfinished credential for the same gift.** Revoke the old
  generation before issuing the next. A failed write does not restore
  the old credential. Read-only verification never rotates a credential.
- **Retire an Acorn.** Require independent settlement evidence. Abandoned
  unfunded drafts may be cleaned up under a separate future expiry rule
  only after ruling out value and pending funding. An overwrite is
  insufficient evidence.

Four gifts can each have a successful read-back on the same card. Only
the last credential remains on that physical copy. Before live funding,
require a fresh matching tap for the selected gift and recheck its
generation under lock before approving any debit. Reject stale or
mismatched requests without moving funds. This proves possession at
that moment, not exclusive possession or future access.

## Dormancy and bearer rights

Keep **activity**, **lifecycle** and **balance** separate. For a committed
bearer gift, measure inactivity from its last confirmed positive bearer
transaction. A balance inquiry, failed payment, new card write or operator
poll does not reset that clock. Classify inactivity independently of the
amount remaining. Reconcile an apparently empty gift under the exhaustion
rules below, regardless of how recently it was used.

A dormant card may simply be in a drawer. Under current terms the bearer
can still spend or redeem it. Inactivity alone never revokes a credential,
retires an Acorn, releases a mint obligation or credits a donor. Keep
outstanding Cash and each Clear mint and unit in the inventory even if
the bearer may have lost access.

**Future option, disabled.** OakGate could offer a policy that returns
remaining committed balances to the original funding wallet after a
disclosed period of inactivity. No threshold has been chosen. Such a
policy would change the promise of indefinite bearer access. It would
need separate terms fixed at issuance, notice before acceptance, explicit
rules for renewed activity and pending claims, and a separately designed
settlement path. Revision 0005 bars ordinary returns after acceptance.
Do not reuse unused-gift expiry for this purpose, apply new terms
retroactively or reach into a claimed personal wallet.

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

> To keep this gift, make a purchase or redeem the funds into a wallet
> before the deadline. Checking your balance or registering does not count.
> One successful purchase keeps every remaining balance available. Anyone
> with a copy can use the card first.

| Event | Effect on the whole gift |
| --- | --- |
| Write, verify, fund or activate | No commitment. Only activation starts the return period. |
| Tap, balance inquiry, registration, sign-in or abandoned review | No commitment. The original deadline stands. |
| Zero-value action, fee alone or declined payment | No commitment. |
| Reserved payment with an unknown outcome | Block competing decisions until it resolves. |
| First confirmed positive purchase | Permanently committed across every asset. |
| Valid redemption decision | Fix one destination and block expiry, spending and competing claims while transfers settle. |
| First confirmed positive redemption delivery | Permanently committed. Complete all remaining deliveries to the same wallet. |
| Unused at the deadline with no unresolved decision | Refuse further use. Return to the original funding Acorn only. |
| Committed but idle for years | No return. Registration remains optional. |
| Last balance spent anonymously | Stop new activity. Retire as exhausted once verified empty and settled. |

There is no discretionary recall. Restrict incoming transfers and top-ups
during the pilot. Unexpected deposits require investigation before sweeping
or closing. Never silently award unrelated value to the giver.

## One decision under contention

Store the original funder and stable wallet identity, immutable policy,
activation and deadline, first acceptance, current credential generation,
open debit reservations and one mutually exclusive disposition per gift.
**Redeem** and **return** each fix one destination. **Exhausted** has
no destination and initiates no transfer. A purchase never selects a
redemption destination.

1. Serialize authorization, debit reservation, redemption and expiry on
   the gift. Check authoritative server time under lock on every new
   operation. At or after the deadline refuse new spending and redemption
   of an unaccepted gift even if the worker is down. Balance requests may
   show an expired notice without exposing balances.
2. If an authorized purchase reserved funds before the deadline, fence new
   activity at expiry and reconcile it first. A confirmed purchase wins
   even if confirmation arrives late. Restore bearer use if any balance
   remains. Otherwise check for exhaustion. If all attempts definitively
   failed and the gift is uncommitted, proceed with return. Uncertainty stays
   blocked for review. A review screen by itself is never a reservation.
3. For [redemption](059-claim-a-gift-card.md) use the confirmed personal
   destination. For expiry use the original funding wallet. Commit the
   disposition, permanent credential revocation, invalidation of challenges
   and durable transfer work together. Never do external I/O under the
   database lock. If the destination is unavailable, retain the obligation
   and block disbursement for review. A replacement login is insufficient.

The first valid redemption decision before the deadline locks the winner
even if the transfer completes later. This lock is distinct from the first
financial receipt. While a delivery is delayed, failed or uncertain, keep
the obligation with the winner. Never redirect it to the giver. A return
to the giver never counts as bearer acceptance.

## Fully spent without registration

A gift starts with 5 sats, 8 Red credits and 8 Blue credits. Spending one
sat commits all three balances. Spending the remaining Cash and all Red
credits still leaves 8 Blue credits available without a deadline. When the
bearer spends the last Blue credit, OakGate should retire the gift
automatically as **exhausted**. No claim, expiry wait or return is required.

1. After every confirmed payment, check the expected remaining amounts,
   including fees, across Cash and every Clear issuer, unit and keyset.
   A positive residual, including dust, prevents retirement.
2. When the expected balance reaches zero, block new spending and
   redemption. Check a fresh Acorn inventory and reconcile open payments,
   pending receipts, transfers and liabilities. A zero display or failed
   inventory read is insufficient. Keep uncertain value recoverable.
3. As soon as the source is independently verified empty and settled,
   record exhaustion, revoke the credential and retire exactly once.
   If checks are incomplete, retry reconciliation after settlement.
   Neither an empty claim nor inactivity can trigger this transition.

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
   [Gifts](063-gifts.md). Keep redemption details private from the giver.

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

## Model and implementation boundary

The offline model in `trials/gift_lifecycle.py` tracks expected amounts
by asset. The caller supplies independent evidence of emptiness and final
settlement. Run the policy tests and isolated settlement trials together.

~~~sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/test_gift_lifecycle.py trials/test_gift_settlement.py
~~~

Revision 0005 currently allows only redeem and return, and requires
acceptance by the time redemption revokes the credential. Before live
checkout, add durable support for exhaustion and distinguish the winner
lock from positive delivery evidence. No live worker implements these
transitions yet.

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
