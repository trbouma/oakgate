# Gift commitment, revocation, expiry, return and retirement

**062 · Updated 18 December 2026 · Preferred lifecycle design**

[Two-way payments](074-two-way-allocation-cards.md) are live in the pilot.
Personal redemption, [originator revocation](075-revocable-allocations.md)
and automatic returns remain proposed.

**A purchase settles the amount spent. Redemption secures the remainder.**
For a revocable allocation the original giver can end bearer access
before expiry, even after first use. Otherwise the fixed deadline ends
access. Both triggers return what remains to the original funding wallet
unless a personal wallet already won redemption.

Alice gives Bob 100 sats and 10 Red credits for 30 days. Bob spends
40 sats and 3 credits. Ignoring fees, the first decision determines who receives the remainder.

| What happens next | Bob’s personal wallet receives | Alice gets back |
| --- | --- | --- |
| Alice revokes before Bob redeems | Nothing | 60 sats and 7 credits |
| Bob registers but leaves the balance on the card until expiry | Nothing | 60 sats and 7 credits |
| Bob secures redemption before revocation or expiry | 60 sats and 7 credits | Nothing |

## What commitment means

The first confirmed positive purchase records acceptance for accounting.
It never extends the deadline or protects the unspent portion from return.
Registration, a balance check and an abandoned claim have no financial
effect. A bearer may make repeated purchases without registering until
revocation, expiry or exhaustion. Immediate redemption requires no purchase.

**Redeem Gift Card** sweeps the entire remaining balance into a new or
existing personal Acorn. The first valid claim recorded before revocation or expiry
fixes the destination and revokes all copies of the bearer credential.
A delayed transfer remains owed to that wallet. Confirm receipt for each
asset before reporting completion. Only funds still in the gift and
free of prior obligations can return to the donor.

## Keep the same card

After successful redemption, offer **Use this card with my wallet** or
**Done**. Authenticate the recipient and ask them to tap the original
card. Confirm replacement, write a fresh personal wallet credential,
verify it and then activate it. See [same-card pairing](059-claim-a-gift-card.md#optional-second-tap).
Copies of the former gift credential cannot access the personal wallet.
Card sign-in remains a separate choice. If the rewrite fails or is skipped,
the redeemed funds stay in the personal wallet. Neither the old deadline
nor the donor’s return rights follow them.

## Donor attribution and bearer privacy

OakGate records the original donor internally. At preparation,
`bearer_provisions.funder` identifies the funding account. At approval,
`gift_lifecycle.origin_wallet` records the stable wallet ID. Preserve
that association through commitment and settlement so a login change
cannot redirect a return. Never infer the donor from a card serial
number, a current email address or the person presenting the card.

Attribution alone grants no authority. For gifts issued under revocable
terms, the original funding wallet may initiate a return through
[Revoke and reclaim](075-revocable-allocations.md#revoke-and-reclaim).
This action requires no tap and invalidates every copy. The donor can
also finish issuance and receive receipts for their own transfers. Defer individual
post-handoff tracking, including individual acceptance notifications in
[Gifts](063-gifts.md). Keep bearer activity, identity and the destination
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

Dormancy is an observation only. It neither triggers a return nor limits
the originator’s right to revoke. A lost or overwritten card keeps its
original terms. Never add recall rights or change a deadline retroactively.
Personal wallet balances are outside the gift lifecycle.

## The promise on the card

At [creation](061-android-create-gift-card.md), offer a fixed term
(7, 30 or 90 days, proposed default 30). Show the policy before funding
and freeze it on activation. Compute the exact UTC deadline using
24-hour days. Display date, time and zone at handoff, balance inquiry,
checkout and redemption. The unfunded draft deadline is separate.

Give Alice a printable or handwritten handoff summary with the original
amounts, participating checkout instructions, deadline and copy risk.
No credential or private label belongs on the summary.

> The giver can cancel this gift before you redeem it. To keep the
> remainder, redeem into your own wallet before cancellation or expiry.
> Registration alone does not secure it. Anyone with a working copy can
> spend or redeem first.

| Event | Effect |
| --- | --- |
| Preparation, writing or funding | No bearer access until activation starts the term. |
| First positive purchase | Record acceptance. Keep the deadline and agreed recall terms. |
| Incoming payment | Add confirmed value under the same terms. Keep the original giver and deadline. |
| Review, registration or balance check | No priority over another decision. |
| Originator revokes an eligible allocation | Disable all copies immediately on commit. Reconcile earlier operations before returning the remainder. |
| Valid redemption wins first | Deliver to the personal wallet even if some transfers finish later. Reject recall. |
| Expiry wins first | Block new activity and return the reconciled remainder. |
| Fully spent | Verify emptiness and retire as exhausted. No return transfer. |

Before an incoming payment, disclose that the original giver receives
all unspent contributions on revocation or expiry. Require explicit
acceptance. Investigate unexpected deposits separately.

## One decision under contention

Store the original funder and stable wallet identity, immutable policy,
activation and deadline, first acceptance, current credential generation,
open purchase and incoming reservations and one exclusive decision.
Redemption selects the personal wallet. Return selects the origin wallet
and records either expiry or originator revocation as its trigger.

1. Serialize reservations, redemption, revocation and expiry on the
   gift. Check server time under lock. At the deadline expiry wins
   unless another decision already committed. A worker delay grants
   no extra time.
2. On revocation or expiry, freeze all copies, invalidate reviews and
   challenges and queue durable reconciliation in the same transaction.
   Earlier reservations can settle but cannot reopen access. An open
   reservation blocks redemption and disbursement, never the freeze.
3. Subtract confirmed purchases and fees, include confirmed contributions
   once, release definitive failures and keep uncertain outcomes on hold.
   After reconciliation, verify the residual or check exhaustion. Never
   perform external transfers under the database lock.
4. For [redemption](059-claim-a-gift-card.md), lock the confirmed personal
   destination, invalidate bearer access and queue delivery atomically.
   An unavailable destination requires review, never redirection.

The first valid redemption decision before revocation or expiry locks the winner
even if the transfer completes later. This lock is distinct from the first
financial receipt. While a delivery is delayed, failed or uncertain, keep
the obligation with the winner. Never redirect it to the giver. A return
to the giver never counts as bearer acceptance.

## Fully spent without registration

A gift starts with 5 sats, 8 Red credits and 8 Blue credits. Spending one
sat records commitment. Spending the remaining Cash and all Red
credits still leaves 8 Blue credits available while the gift remains active. When the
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
   Include confirmed contributions and deduct settled spending and fees. Pause on discrepancies.
2. Persist an intent per disposition and asset with a unique reference,
   gross amount, fees, expected net amount and destination. Disclose return
   fees and who pays at issuance. Require a valid fee policy and supported
   return route for every asset before offering a gift. Block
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

The policy in `app/gift_lifecycle.py` applies the same deadline after a
purchase. It tracks amounts in integer units, reserves the maximum fee
and requires the actual fee when a fee-bearing payment settles. Uncertain
payments keep their hold. Only verified delivery reduces an outstanding
settlement obligation.

PostgreSQL revision `0006_timed_gifts` supports expiry, redemption and exhaustion in
`app/gift_decisions.py`. It records a single destination and an encrypted
breakdown of amounts owed and receipts. A worker can recover the balance
still owed after partial delivery. The claim lock can precede acceptance
evidence. An exhausted gift closes without a destination. The database
continues to classify the underlying bearer wallet as pending and unbound.

Revision 0006 cannot record an early originator return. See
[075](075-revocable-allocations.md#shared-settlement-and-implementation-boundary)
for the proposed policy and freeze required before rollout.

The migration is explicit and PostgreSQL-only. The application still
recognizes 0005. Stop writers and verify a restorable backup before the
offline `upgrade-timed-gifts` command. It refuses to migrate if any prior
approval exists. This keeps earlier terms intact. Existing unfunded drafts
and the optional NFC issuance table are preserved. Recheck runtime grants,
binding counts and issued cards before restarting. No writer permissions
are added. SQLite remains at 0005 for existing offline trials.

## Rehearsing before checkout

With local PostgreSQL tools on PATH and the sibling Acorn mint fixtures,
run the isolated checks from the repository root.

~~~sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q \\
  tests/test_gift_lifecycle.py trials/test_timed_gifts.py \\
  trials/test_gift_nfc.py trials/test_postgres_funding.py \\
  trials/test_gift_settlement.py trials/test_joint_gift_restore.py
~~~

One test funds a synthetic gift with 5 sats and 8 credits from each of
two mints. A simulated merchant receives 3 credits from the first mint.
At expiry the donor receives 5 and 8 credits respectively, plus 1 sat
after 4 sats of simulated sweep fees. The trial loses mint replies,
recovers each delivery by reference and checks independent balances
before retirement. No physical card, production relay or real funds
participate.

## What remains after the live payment pilot

[Milestone 074](074-two-way-allocation-cards.md) records issuance,
funding, checkout and incoming transfers. The next lifecycle work is
to authenticate personal redemption and originator revocation, enforce
the winning decision across all payment paths, and integrate automatic
settlement and retirement. Rehearse competing decisions, interrupted
transfers and joint recovery before enabling these actions.
