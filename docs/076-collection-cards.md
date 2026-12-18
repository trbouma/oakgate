# 076 — Collection Cards and Receive-Only Allocations

**Cascade · Possibility · Proposed design and feasibility tests**

Could a volunteer collect donations without holding the money, managing
an account or carrying a phone? Give the volunteer a way to identify a
verified campaign. Give the donor control over each payment. Bind all
proceeds to the beneficiary before the first contribution.

[Read The Little Orange Box](user-experiences/little-orange-box.md) ·
[Allocation Card types](073-allocation-cards.md) ·
[Two-way pilot results](074-two-way-allocation-cards.md)

## The change in authority

An ordinary gift allows its bearer to spend. A collection starts empty
and accepts contributions only. **Possession authorizes presentation of
a campaign and no movement of funds.** Even the first confirmed donation
must leave the volunteer with exactly the same permissions as before.

| Party | Permitted actions | Boundary |
| --- | --- | --- |
| Campaign organizer | Propose terms, issue cards, suspend intake, revoke a lost card and monitor settlement | Cannot redirect donations or reclaim the proceeds by revoking a card |
| Volunteer or anyone with a copy | Present a card for a donor to read | No spending, balance inquiry, sign-in, record access, redemption, payout or access to donor details |
| Donor | Inspect the verified campaign, choose a supported asset and amount, confirm and check their own receipt | A tap alone never authorizes a debit |
| Beneficiary | Prove control of the receiving wallet and verify delivery for each asset | No access to donor wallets or to another campaign’s funds |
| Settlement worker | Deliver reconciled proceeds to the fixed destination under the approved fee policy | No discretionary payment, change of destination or bearer access |

The organizer and beneficiary may be the same organization. Authority to
receive funds still comes from the beneficiary recorded at issuance.
[Originator reclamation](075-revocable-allocations.md) cannot override it.
Unlike a [concert wristband](user-experiences/concert.md), every contribution
is dedicated to the beneficiary, rather than just the amount left after spending.

## Before the first tap

1. **Verify the beneficiary.** The OakGate operator checks the organization’s
   identity through an independent contact and verifies control of each
   receiving wallet. Record the evidence, verifier and review date. A wallet
   signature alone cannot establish the charity’s identity. Show who verified
   the organization. Make no assertion about tax status.
2. **Fix the terms.** Bind the campaign ID and policy version to the organizer,
   public name and purpose, beneficiary identity, stable destination per
   asset, start and close times in UTC, display zone, contribution and balance
   limits, and fee payer and caps. Keep Cash and each Clear mint and unit
   separate. Verify that the beneficiary can receive each asset. A campaign
   promising the full donation needs a separately funded fee budget.
3. **Issue the cards.** For the first experiment use one empty collection Acorn
   per card, linked to the campaign. Verify each write by reading it back.
   Activate only after verification and within the approved window. This
   isolates a lost card and its outstanding transfers but creates a cost
   to measure when many small collections need settlement.
4. **Preserve the promise.** Freeze beneficiary and settlement terms before
   activation. A proposed change requires a new campaign and fresh donor
   consent. Suspend intake if verification lapses. Hold existing obligations
   for review if the original destination becomes unavailable.

## At the door

Start with a donor and a campaign on the same OakGate server. Resolve the
NFC reference and current generation against the server’s campaign record.
Treat the tag as copyable and untrusted. Never use a printed logo, tag
label, URL or embedded payment address as proof of the destination.

Show the verified beneficiary and campaign before amount entry. The donor
can compare them with an independently published announcement. If a card
has been substituted, the donor must be able to cancel without payment.
An unknown, expired, revoked or unverifiable card cannot fall back to a
personal payment or a gift transfer.

Show the exact mint and unit, contribution, fees, total debit, expected
beneficiary amount and deadline. Bind a short-lived, single-use confirmation
to the authenticated donor, card generation, campaign, policy, destination
and quote. Recheck these and the limits under lock immediately before
reserving the transfer. Reject a stale review without debiting the donor.

Use Acorn’s recoverable transfer and journal with a unique operation
reference. An uncertain result stays pending. Reconcile the same transfer
before permitting another attempt. Count a contribution once only after
verified receipt by the collection Acorn.

## Closing the box

| Trigger | Stop immediately | Preserve |
| --- | --- | --- |
| Lost card or volunteer withdrawal | Disable that credential and all copies, including open reviews | Earlier reservations and the beneficiary’s entitlement. Issue a separate empty card if needed. |
| Campaign suspension | Block new contributions across the campaign | Existing obligations and original terms. Only still-valid cards can resume after review. |
| Deadline or authorized early closure | Permanently close intake and invalidate reviews | The original beneficiary, reconciliation records and all amounts due |

Serialize revocation, closure and authorization. Check server time on each
attempt even if the scheduler is offline. If the freeze wins, reject the
attempt. If reservation wins, resolve it before finalizing the balance.
Include a late confirmed contribution once. Release proven failures.
Never assume a timeout means failure.

After closure, compare confirmed receipts with Acorn inventory and pending
operations. Persist one settlement obligation per collection and asset,
with stable references for individual transfer legs. Reuse the
[settlement and retirement process](062-gift-lifecycle.md#oakgate-background-worker).
Verify delivery at the beneficiary independently. If Cash arrives and
Clear stalls, resume only the unresolved leg. Escalate uneconomic amounts,
unexplained deposits and fee overruns without changing the destination.
Retire an empty card only after checking there are no open obligations.
An unused card can close without a transfer.

## What a receipt proves

- **Donor receipt.** Show pending, failed or confirmed collection, with
  campaign, beneficiary, asset, amount, fees, time and a private reference.
  A confirmed contribution is distinct from final payout. This receipt
  makes no tax claim.
- **Campaign report.** Show confirmed contributions, fees by payer,
  verified deliveries, unresolved amounts and remaining inventory for
  each asset. Separate pending attempts from confirmed totals. Publish
  aggregate figures only, suppressing small groups that could identify donors.
- **Volunteer view.** Provide a way to report a lost card using an issuance
  reference. Keep donor identity, payment history and totals private.
  Exclude raw card credentials and wallet material from logs.

## Feasibility before a pilot

[Milestone 074](074-two-way-allocation-cards.md) demonstrated incoming
payments to funded, spendable gifts. The existing gift flow expects
positive funding and a live balance. It cannot safely activate an empty
collection or enforce these restrictions through a change of wording.

Introduce a distinct, versioned collection policy and server-side
authorization checks across every access path. Keep it disabled by
default. Never reinterpret existing gifts or personal cards. Keep all
wallet key operations inside Acorn. Start with synthetic funds.

| Experiment | Evidence required |
| --- | --- |
| Issue an empty card and accept Cash and two Clear issuers sharing a unit | Verified beneficiary, correct first deposit, separate balances and no bearer spending rights |
| Present a copy at POS, sign-in, personal redemption, gift funding, pairing and reclamation endpoints | Every unauthorized action fails on the server, even with a modified client |
| Replace a tag, change a destination or revoke during review | The donor sees the resolved beneficiary. A changed or cancelled authorization cannot be submitted. |
| Lose a mint reply, repeat a tap and race the deadline | One donor debit, one confirmed contribution and no unaccounted value |
| Restore the database and journal after a partial payout | No duplicate delivery, no redirection and no retirement while a balance remains |
| Close 1,000 cards together, including empty cards and tiny balances | Measure settlement time, total fees, unresolved cases and operator workload. This is a proposed test size. |
| Observe a donor and volunteer at a doorstep | Both can explain who receives the money, how to report a lost card and what a pending receipt means. |
