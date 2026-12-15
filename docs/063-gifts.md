# Gifts in the OakGate wallet

**063 · 15 December 2026 · Proposed browser and Android experience**

Open **Gifts** from the wallet home page to give a card, redeem one or
finish something you started. A gift card can also be spent at a
participating checkout without registration.

## Example page

> **Gifts**
>
> **Create Gift Card** · **Redeem Gift Card**
>
> **Needs attention** · Birthday · Card verified · **Review funding**
>
> **Awaiting use** · 2 cards · 1,500 sats · 10 Red credits
>
> Community welcome · 500 sats + 10 Red credits · Returns if unused in 12 days
>
> Conference · 1,000 sats · No expiry
>
> **View accepted gifts** · **View history**

Show original amounts for active unused gifts only in the outstanding
summary. Separate Cash and each Clear mint and unit, even if display names
match. Distinguish returnable gifts from permanent ones. Outstanding amounts
are outside the giver's available balance. Exclude unfunded drafts, pending
returns and accepted gifts. An empty page explains both actions and the
risk of sharing a copyable card.

## Giving a card

[Create Gift Card](061-android-create-gift-card.md) opens the Android
workflow. Let Alice assign a private label and choose a return policy.
At activation show **Ready to give**, the exact acceptance deadline with
time zone or **No expiry**, and a handoff summary she can share without
credentials. The deadline runs from activation even if she gives it away
later. No handoff button or proof of delivery is required.

| Section | Status | Action |
| --- | --- | --- |
| In progress | Preparing, awaiting card, verified | Resume the same gift or cancel before submission. |
| In progress | Checking payment | Check each delivery. Keep the card. |
| Active | Ready to give / awaiting use | View original receipt, terms and handoff instructions. |
| Active | Checking an earlier payment at expiry | Wait for reconciliation. No manual recall. |
| Accepted | Accepted | View original receipt only. |
| History | Returning | View confirmed and outstanding returns by asset. |
| History | Returned | View return receipt, fees and amounts credited. |
| History | Cancelled or draft expired | View closure and start a separate gift. |
| Needs attention | Unresolved operation | Resume the permitted action or use a support reference. |

Details show the label, original assets, creation and activation dates,
policy, exact deadline and giver-visible milestones. Pair countdowns with
absolute dates. Refresh on resume and at the deadline. Only server state
can mark a gift returned. Show a stale-data notice offline.

After acceptance show **Accepted** for both first payment and redemption.
Never show Alice which occurred, who received it, the merchant, what was
spent, remaining balances, subsequent purchases or registration status.
Suppress recipient-side activity from giver notifications and exports too.

## Receiving a card

**Redeem Gift Card** explains the [first valid claim rule](059-claim-a-gift-card.md).
Offer sign-in and personal wallet setup if needed. Show an existing wallet
as the destination when available. Review the exact amounts and fees
before committing. After the decision show **Redeeming**, per-asset
progress and finally **Redeemed** in the recipient's history. Offer an
optional rewrite with a new personal credential. Never expose the giver's
private label or attach the gift's transaction history to the recipient.

## Delivery and access

Use one hosted page with the existing session. Browsers can review
progress, receipts and private labels. Use the verified Android wallet
for issuance and redemption taps. A browser handoff carries only a
short-lived reference, requires the same account and resumes from
server state. POS credentials grant no access to Gifts.

Scope every list, detail, action and receipt to the authenticated party.
Keep sender and recipient projections separate even when one person
uses both features. Validate permissions again on each mutation. Preserve
ordinary wallet access if the pilot is disabled, and keep status and
recovery available for outstanding obligations.

Before launch test account switching, browser refresh, interrupted NFC,
large text, screen-reader status announcements, identical credit labels,
time-zone changes, partial returns and a delayed [expiry worker](062-gift-lifecycle.md).
