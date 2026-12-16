# Gift campaigns and the return of unused funds

**068 · Design proposal · No live campaigns, funding or automatic returns**

A community group wants to distribute 10,000 NFC cards at an event. People
can spend anonymously or move their gift into a personal wallet. The group
wants unused allocations back for the next event, without learning who
attended, who registered or where anyone spent the money.

A **campaign** groups gifts from one funding wallet under common terms.
Each gift still has its own Acorn, credential, deadline and settlement
record. The [individual gift lifecycle](062-gift-lifecycle.md) decides
what happens to each balance. Closing the campaign stops new issuance.
It cannot recall cards or shorten their terms.

## What comes back to the donor?

Suppose every card carries 100 sats and 10 ImagineIF Credits from the
same Clear mint and unit. Each gift has 30 days from activation for its
first qualifying transaction. Assume all cards were funded and activated,
all payments have settled, and there are no fees.

| Outcome | Gifts | Original Cash allocation | Original Clear allocation |
| --- | ---: | ---: | ---: |
| Issued | 10,000 | 1,000,000 sats | 100,000 credits |
| Accepted by purchase or wallet transfer | 3,500 | 350,000 sats | 35,000 credits |
| Unused at expiry and returned | 6,500 | 650,000 sats | 65,000 credits |

The group can distribute the **650,000 sats and 65,000 credits** again
once its Acorn confirms receipt. The accepted row measures original
allocations. It says nothing about how much people spent or still hold.
A person who spends one sat keeps access to the other 99 sats and all
10 credits. Even if they never register, none of that gift returns at
the acceptance deadline.

Unused gift value is sometimes called *breakage*. Here the proposed
return policy directs eligible unused funds to the original donor.
Only a confirmed return counts as money available for another campaign.

## From campaign setup to settlement

1. **Set the terms.** Record the donor's stable funding wallet, campaign
   name, card count, Cash in sats, each Clear mint URL and exact unit,
   amounts per card, fee limits and acceptance policy. Show the total
   commitment and fees by asset. Offer a deadline or **Never return**.
   Do not offer a returnable asset without a viable return route.
2. **Issue individually.** Give each planned gift a stable campaign slot
   and retry key. Resuming an interrupted batch must reuse that slot.
   A prepared or written card does not count as funded. Require a fresh
   matching tap before authorizing funding and bind the approval to the
   current credential generation. A previous read-back may describe a
   card that has since been reused.
3. **Activate and hand over.** Confirm every funding leg before activation.
   Freeze each gift's terms and calculate its own deadline. Print the
   amounts, deadline with time zone, acceptance rule and copy risk for
   the bearer. Cards activated on different days can expire on different
   days. Give out only cards confirmed ready.
4. **Accept or return.** A confirmed positive purchase or positive net
   delivery to the winning personal wallet commits the whole gift.
   Registration, a balance check and a failed transaction do not count.
   At expiry, resolve in-flight payments and honor any locked redemption
   destination before deciding eligibility. Never send a disputed leg
   to the donor while its outcome is unknown.
5. **Reconcile and reuse.** Return eligible assets to the recorded funding
   wallet only. Track gross amounts, fees, confirmed net receipts and
   unresolved amounts separately. If Cash arrives while Clear is delayed,
   retry only a proven unsent leg. Retire the source once independently
   verified empty and settled. Preserve evidence for recovery.

A bulk run needs bounded batches, per-wallet spending reservations and
restartable work. A campaign identifier never authorizes a debit. Pause
new issuance when the budget or a fee limit is reached. Existing bearer
rights and settlement work continue. Before scaling up, rehearse parallel
issuance, duplicate submissions, worker restarts and simultaneous expiry
with synthetic gifts. See [gift storage](065-gift-storage.md) and
[funding recovery](066-gift-funding-recovery.md).

## Donor attribution and reporting

OakGate keeps the original donor association internally to route returns
and reconcile transfers. Donors need their own issuance and settlement
receipts. Individual post-handoff monitoring is deferred.

A future campaign summary could show counts issued, accepted, redeemed,
awaiting a decision and returned. Count each accepted gift once, even
when someone spends first and redeems later. Redemption is a subset of
acceptance. Show allocation, pending return, fees and net receipts in
sats and separately for each Clear mint and unit. Never add unlike units.

Do not provide a list of recipients, per-card activity, remaining bearer
balances, redemption destinations or individual dormancy flags. Suppress
small groups and granular time filters that would reveal a person's
activity by comparing totals. A donor cannot initiate a recall.

## Reusing cards and handling dormancy

A physical card can serve many campaigns. Its holder decides whether to
overwrite it. Replacing the NFC records neither cancels the old gift nor
proves all copies are gone. An unused returnable gift can still expire.
A committed gift can remain outstanding even when the last usable copy
is lost. Never count an overwrite as recovered value.

For now, **committed balances have no dormancy deadline**. A future
policy could permit a return to the attributed donor after prolonged
inactivity only for gifts issued under explicitly disclosed terms.
There is no threshold or recovery job today. Existing commitments and
completed personal-wallet transfers stay outside that proposal. See
[dormancy and bearer rights](062-gift-lifecycle.md#dormancy-and-bearer-rights).

## Delivery boundary

The [Android pilot](067-android-gift-nfc.md) prepares and verifies inactive,
unfunded cards. Campaign budgets, batch issuance, pre-funding checks,
live settlement workers and donor reporting are future work. The example
above is a design exercise, not a production capacity or return estimate.
