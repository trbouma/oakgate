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
> **Issuance receipts** · **Return receipts**

Keep draft actions and the giver’s own receipts available. Do not offer
individual post-handoff monitoring. Future [campaign summaries](068-gift-campaigns.md)
can report aggregate spending, redemption and returns by asset.

## Giving a card

[Create Gift Card](061-android-create-gift-card.md) opens the Android
workflow. Let Alice assign a private label and choose a fixed term.
At activation show **Ready to give**, the exact expiry with
time zone, and a handoff summary she can share without
credentials. The deadline runs from activation even if she gives it away
later. No handoff button or proof of delivery is required.

| Section | Status | Action |
| --- | --- | --- |
| In progress | Preparing, awaiting card, verified | Resume the same gift or cancel before submission. |
| In progress | Checking payment | Check each delivery. Keep the card. |
| Issued | Ready to give | View the original receipt, terms and handoff instructions. |
| Issued | Revocable allocation | Review the original terms and choose **Revoke and reclaim**. |
| History | Revoked · Settling payments | Card access has stopped. Wait for earlier purchases and contributions to settle. |
| History | Returning | View confirmed and outstanding returns by asset. |
| History | Returned | View return receipt, fees and amounts credited. |
| History | Cancelled or draft expired | View closure and start a separate gift. |
| Needs attention | Unresolved operation | Resume the permitted action or use a support reference. |

Details show the label, original assets, creation and activation dates,
policy, exact deadline and giver-visible milestones. Pair countdowns with
absolute dates. Refresh on resume and at the deadline. Only server state
can mark a gift returned. Show a stale-data notice offline.

Explain when remaining balances return. For a
[revocable allocation](075-revocable-allocations.md#revoke-and-reclaim),
require confirmation before permanently disabling every copy. No physical
tap is needed. An earlier redemption decision prevents recall. Otherwise
revoke immediately on commit and settle the remainder separately.
For gifts without this right, keep the original expiry terms. Show the donor their own confirmed
credits and fees. Do not show individual purchases, live balances, the
recipient’s identity or registration status. A donor may infer usage from
their own return amount, particularly for a single gift.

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
