# Gift campaigns and the destination of unspent balances

**068 · Design proposal · No live campaigns or automatic returns**

A community group wants to distribute 10,000 NFC cards at an event. People
can spend anonymously or move their gift into a personal wallet. The group
wants all unspent balances back for the next event, without learning who
attended, who registered or where anyone spent the money.

A **campaign** groups gifts from one funding wallet under common terms.
Each gift still has its own Acorn, credential, deadline and settlement
record. The [individual gift lifecycle](062-gift-lifecycle.md) defines
when a balance is eligible for settlement. A campaign could also specify
who receives that balance. Closing the campaign stops new issuance.
Closing a campaign cannot recall cards or shorten their terms.
[Individual originator revocation](075-revocable-allocations.md) is a
separate proposal for gifts explicitly issued with that right and an
originator return destination. It cannot override a promised beneficiary.

## Configurable disposition policies

A **disposition policy** specifies where each asset goes if it remains
in a gift at expiry. The original funding wallet stays on record even
when another wallet is entitled to the remainder. The following choices
extend the donor-return model in 062 and are proposed for campaigns only.

| Choice at issuance | Destination of eligible balances | Example |
| --- | --- | --- |
| Return to originator (default) | Original funding wallet | Unused earthquake relief goes back to the agency. |
| Donate to charity | Verified charity wallet or its agreed payout route | Festival wristbands support a local music fund. |
| Community reinvestment | Designated community treasury | Market credits replenish a neighbourhood fund. |
| Program replenishment | Dedicated program wallet | A school reuses the balance for next term’s meals. |

### Agree before issuing

1. Record the funding wallet, selected policy, beneficiary name and stable
   destination for Cash and each exact Clear mint and unit. Verify control
   and asset acceptance. Use the donor default for ordinary gifts. Reject
   an incomplete designated route rather than silently substituting the donor.
2. Select a duration from activation or one fixed campaign deadline.
   Store the exact instant and display the local date, time and time zone.
   Refuse activation at or after the deadline. Late arrivals at an event
   get the same cutoff as early arrivals.
3. Show the terms before ticket purchase or acceptance and again at
   handoff. Include redemption rights, fees, who receives the remainder
   and how credits will be settled. Bind a versioned copy of those terms
   to each funding approval. A change requires a new version for future
   gifts. Organizers cannot redirect existing gifts, even after expiry.

### Settle once, confirm receipt

At the deadline stop new spending and claims. Honor a redemption locked
before expiry, even if delivery is still pending. Resolve any payment
already in flight before calculating the residual. A fully spent gift
contributes zero. A partially spent gift contributes only its remainder.

For each eligible asset, persist the destination and a stable transfer
reference before dispatch. Reconcile the original attempt after an
interruption. Hold an unavailable destination, uncertain payment or
failed conversion for review. Never redirect, count it as delivered or
resend merely because the deadline passed. Keep the obligation open until
the intended beneficiary’s receipt is verified.

### The concert that gives back

[Follow Jo’s wristband from admission to the encore](user-experiences/concert.md).

A sponsor funds 20 credits on each of 20,000 general admission bands.
At a common 11 pm cutoff, 400,000 issued credits less 340,000 spent
leaves 60,000 eligible credits, assuming no redemptions, pending payments
or fees charged to the gifts. If attendees instead redeemed 5,000 of
those credits before expiry, only 55,000 would qualify.

A charity might accept those exact credits directly. In the concert
example the issuer instead agrees to pay the fund $1 per eligible credit,
with the sponsor covering fees. Record the rate, currency, fee payer,
issuer and payout destination in advance. Reconcile credits received by
the issuer separately from the charity’s dollar receipt. Count **$60,000
donated** only once the fund confirms that payout. The dollar settlement
is an external agreement. OakGate cannot infer a conversion rate from a
Clear unit or a successful transfer to the issuer.

## Earthquake relief in the first 30 days

*Hypothetical use case for the proposed campaign model.*

[Read the illustrated story and compare Maya’s choices](user-experiences/bus-home.md).

An earthquake displaces 2,000 households. An aid agency wants families
to buy essentials immediately, even if they have lost their phones or
cannot register for a wallet. It also wants families to be able to save
for expenses that come later, such as transport home or building repairs.

At a relief centre, staff activate one NFC card per household at handoff.
Each card carries **50,000 sats in Cash and 100 local Clear credits**.
Participating shops accept Cash. A network of local grocers and pharmacies
also accepts the credits. The agency assumes that participating checkouts
have connectivity and provides a staffed redemption desk with internet
access for people who need help before the deadline.

Staff give each household a slip showing the exact expiry date, time and
time zone. They explain the choice in plain language.

> You have 30 days to use this card. You can pay at participating shops
> without opening an account. To keep anything left over, move it into
> your own wallet before the deadline. Opening an account or making a
> purchase alone won't save the rest. Bring your card to the relief desk
> if you need help.

### One household’s choice

On the first day, Maya spends 20,000 sats on transport and 40 credits on
groceries. She taps the card at checkout without registering. Her family
has a place to stay for now, but she expects to pay for the journey home
after the relief period ends.

On day 12, Maya registers with OakGate, opens a personal wallet and
selects **Redeem Gift Card**. She taps the card, reviews the destination
and amounts, and confirms. OakGate locks her claim before the deadline
and sweeps the remaining 30,000 sats and 60 credits into her wallet.
If one transfer takes longer, the agency cannot reclaim it while it settles.

**The two balances are now Maya’s permanent holdings.** The campaign
deadline no longer applies to them. She can choose **Use this card with
my wallet** to put a fresh personal credential on the same card. The old
gift credential and any copies stop working. Maya keeps the funds even if
she skips this step or the card rewrite fails.

### Where the remaining aid goes

Assume zero fees and the same starting allocation for each household.

| Household action before expiry | Kept in a personal wallet | Returned to the agency |
| --- | --- | --- |
| Maya spends part and redeems the rest | 30,000 sats and 60 credits | Nothing |
| Another household spends the same amounts and keeps only the card | Nothing | 30,000 sats and 60 credits |
| A household never uses the card | Nothing | 50,000 sats and 100 credits |
| A household redeems the full allocation immediately | 50,000 sats and 100 credits | Nothing |

After pending payments settle, the agency can use confirmed returns for
a second round of relief. It can report aggregate amounts spent, redeemed
and returned without a list of household purchases.

The deadline discourages stockpiling cards because holding a stack of
them past day 30 preserves no spending power. It still lets families
save without rushing to buy things they do not need. Someone could
collect several cards and redeem them before expiry, so the agency
handles duplicate distribution separately at handoff. The deadline
alone cannot enforce one allocation per household.

## Discouraging secondary circulation

The goal is to let people spend without registering while discouraging
the use of gift cards as a parallel currency. **The deadline belongs to
the gift and follows it through every handoff.**

Suppose a recipient passes a 30-day gift to a friend after 28 days.
The friend has two days left. A purchase reduces the balance without
extending that window. The campaign does not allow top-ups. Even with
the physical card in hand, the friend cannot know whether someone kept
a working copy of the credential.

Show the exact expiry date, time and time zone at handoff and at balance
inquiry. Explain that the bearer can spend before expiry or secure a
transfer to a personal wallet to keep the remainder. Otherwise, after
pending transactions settle, the unspent Cash and Clear credits go
to the beneficiary disclosed at issuance.

These limits can make repeated resale less attractive. People can still
pass on, sell or copy a card before expiry, including for illicit use.
Campaign organizers should not promise that expiry prevents such use or
that only the intended recipient can spend the gift.

## What comes back to the donor?

This example uses the default return-to-originator policy.

Suppose every card carries 100 sats and 10 ImagineIF Credits from the
same Clear mint and unit. Each card expires 30 days after activation.
Assume zero fees, no unresolved transfers and the following outcomes.

| Outcome | Cards | Cash returned | Credits returned |
| --- | ---: | ---: | ---: |
| Fully spent | 2,000 | 0 | 0 |
| Spent 50 sats and 5 credits each | 4,000 | 200,000 sats | 20,000 |
| Redeemed the full gift into personal wallets | 1,000 | 0 | 0 |
| Never used | 3,000 | 300,000 sats | 30,000 |
| **Total** | **10,000** | **500,000 sats** | **50,000** |

Of the original 1,000,000 sats and 100,000 credits, participants spent
400,000 sats and 40,000 credits and redeemed 100,000 sats and 10,000
credits. The donor recovers the other half once its Acorn confirms receipt.
A committed gift can contribute both spending and a return. Counting
accepted cards alone cannot measure the amount used.

## A path from a gift to a personal wallet

A participant can spend anonymously until the deadline. To keep the
remainder, they can register or sign in and [redeem the gift](059-claim-a-gift-card.md)
before expiry. The sweep transfers value out of the campaign permanently.
The participant can then pair the same physical card to their personal
wallet using a new credential. The donor gains no access to that wallet.
Registration alone leaves the deadline intact.

## From campaign setup to settlement

1. **Set the terms.** Record the donor's stable funding wallet, campaign
   name, card count, Cash in sats, each Clear mint URL and exact unit,
   amounts per card, fee limits, deadline rule and disposition policy. Show the total
   commitment and fees by asset. Require an expiry for every card.
   Check a viable settlement route for every asset.
2. **Issue individually.** Give each planned gift a stable campaign slot
   and retry key. Resuming an interrupted batch must reuse that slot.
   A prepared or written card does not count as funded. Require a fresh
   matching tap before authorizing funding and bind the approval to the
   current credential generation. A previous read-back may describe a
   card that has since been reused.
3. **Activate and hand over.** Confirm every funding leg before activation.
   Apply the approved deadline rule. Print the amounts, expiry with
   time zone, redemption rights, beneficiary and copy risk for the bearer. Give out only cards confirmed ready.
4. **Spend, redeem or settle.** Earlier purchases never cancel expiry.
   At the deadline block new spending and claims. Honor any redemption
   already locked to a personal wallet. Otherwise resolve outstanding
   debits and apply the approved policy to each remaining asset,
   including partially spent balances. Hold uncertain amounts for review.
5. **Reconcile and reuse.** Send eligible assets only to their recorded
   destinations. Track gross amounts, fees, confirmed net receipts and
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

A future campaign summary could show totals issued, spent, redeemed,
pending reconciliation, returned to donors and delivered to other
beneficiaries, along with fees. Report Cash in
sats and each Clear mint and unit separately. Count gift issuances
independently of physical card reuse. A single gift can
be partially spent and then redeemed or settled at expiry. Never subtract a
whole gift from outstanding value merely because someone used it once.

Do not provide a list of recipients, per-card activity, remaining bearer
balances, redemption destinations or individual dormancy flags. Suppress
small groups and granular time filters that would reveal a person's
activity by comparing totals. Campaign summaries provide no bulk recall action.

## Reusing cards and handling dormancy

A physical card can serve many campaigns. Its holder decides whether to
overwrite it. Replacing the NFC records neither cancels the old gift nor
proves all copies are gone. At expiry the unswept remainder settles
under the original terms, regardless of the last tap or purchase. Never
count an overwrite as recovered value. [Dormancy](062-gift-lifecycle.md#dormancy-and-bearer-rights)
does not change the deadline or create a separate return right.

## Delivery boundary

The [Android pilot](067-android-gift-nfc.md) prepares and verifies inactive,
unfunded cards. [Individual activation](069-gift-activation.md) and
[POS payments](070-pos-gift-payments.md) have passed isolated tests.
The current activation pilot uses durations from activation. Campaign
budgets, batch issuance, common event cutoffs, alternative beneficiaries,
automatic expiry settlement and aggregate reporting remain proposals.

Before enabling new policies, test simultaneous expiry and redemption,
an interrupted concession payment, beneficiary changes after issuance,
an unsupported Clear unit, a failed charity payout and recovery after a
duplicate settlement notification. Verify that existing donor-return
gifts keep their original terms and each confirmed payment counts once.
