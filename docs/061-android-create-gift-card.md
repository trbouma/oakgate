# Create Gift Card in the Android wallet

**061 · 15 December 2026 · Proposed workflow for Phases 5D–5F**

Alice wants to give Bob 100 sats and 10 community credits. She has her
Android wallet and a blank NFC card. Bob needs no account, phone or separate
code. Alice can do everything at home, without a POS terminal.

**Write and verify the card before asking Alice to pay.** A damaged card
should cost her a retry, with no money tied up. A successful tap never
authorizes payment. Alice keeps the card until she sees **Ready to give**.

[Preparation (060)](060-wallet-provisioning.md) is an internal, disabled-by-default
service. [Phase 5C.4](067-android-gift-nfc.md) adds an opt-in Android
pilot for preparation, writing and verification. Funding, activation and
checkout below remain proposed.

## What Alice sees

### 1. [Gifts](063-gifts.md) → Create Gift Card

> **Give someone a wallet on a card**
>
> Use a blank NFC card. Anyone with the card or a copy can spend the gift
> or redeem it first. Give only an amount you're comfortable losing.
> Your own cards and wallet stay separate.
>
> **Choose amounts** · **Cancel**

Use the existing OakGate sign-in. Check for an active personal wallet,
an enabled pilot, connectivity, NFC and a verified Android wallet writer
before creating a draft. Offer **Turn on NFC**, **Update wallet** or
**Open in Android wallet** when appropriate. A browser can explain the
feature and show the signed-in giver's progress. Keep ordinary browser
payments and personal card pairing available.

If a gift is already in progress, show its amounts, last confirmed step
and **Resume gift** first. A different account must see none of it.

### 2. Choose amounts

Offer **Cash** and **Add Clear credits**. Alice can use either or both.
For each Clear row, show the community name, mint address and exact unit.
Let her remove a row before continuing. Show available balances and
per-gift limits alongside the input. Use the same asset selection as Send.

| Example asset | Available | Bob receives | Fee | Alice pays |
| --- | ---: | ---: | ---: | ---: |
| Cash (sats) | 1,234 | 100 | 2 | 102 |
| Red community (red.invalid, credit) | 10 | 10 | 0 | 10 |

These are illustrative amounts. Show fees in their actual asset and keep
totals separate. Never combine credits across mints or convert a shortfall
to Cash. If Alice asks for 11 Red credits and has 3 Blue credits, explain
**You have 10 Red credits available**. Keep the other entries intact.
Require positive whole amounts, one row per enabled asset, within policy.
Check each total including fees before approval.

### 3. Review → Prepare gift

Show the source wallet, what Bob receives, estimated fees, loss terms,
draft deadline and [return policy](062-gift-lifecycle.md).
Offer 7, 30 or 90 days from activation. Explain return fees and that
even after a purchase, the remaining balance returns unless Bob secures
a personal-wallet redemption before expiry. Distinguish an unknown
fee from zero. Let Alice edit or leave without creating anything.

> **Prepare a separate wallet for this gift?**
>
> No funds will move or be reserved. You'll write the card next and
> approve the payment afterward.
>
> **Prepare gift** · **Edit amounts**

Save a stable request key before submitting. OakGate prepares one pending
Acorn and stores the encrypted plan. If initialization is interrupted,
offer **Resume preparation** with the original key. Once saved, changing
the amounts requires cancelling the unfunded draft and starting a new one.
Alice receives no gift recovery phrase, private key or second wallet session.

### 4. Write card → Verify card

> **Hold one blank card against the back of your phone.**
>
> Keep it still while we write and check it. Wait until we ask you to
> remove it.

On **Write card**, open the native Android writer. Check that the tag
supports the required NDEF format, is writable and has room for the
encoded credential. For the first pilot, accept blank cards and allow a
verification retry for this exact unfinished credential. Refuse unrelated
data, active OakGate cards and unrecognized partial writes. Offer **Use
another blank card** without erasing anything.

Write one inactive gift credential. Read the stored record back from the
tag and return it for server verification. On a match, ask Alice to remove
the card and return to **Card verified — awaiting funding**. If contact
was lost, offer **Check this card again** before any replacement. Never
treat a write acknowledgment or the bytes sent to the writer as read-back.

### 5. Review payment → Fund card

Refresh balances, fees, limits and quote expiry. Show the final table
again. If the quote changed, highlight the difference and require approval
of the new totals. If funds are short, keep the card inactive and offer
**Check again** or **Cancel gift** while funding has not started.

> **Fund this card?**
>
> Bob receives 100 sats and 10 Red credits. You pay 102 sats and
> 10 Red credits, including a 2 sat fee. Once payment starts, keep
> the card until OakGate confirms it is ready.
>
> **Fund card** · **Back**

Require fresh approval tied to the signed-in funder and this exact review.
Show **Checking payment** with a separate status for each asset. Allow
Alice to leave and resume. Suppress repeated submissions on the server
even if the phone loses the response.

### 6. Ready to give

Show this screen only after OakGate confirms every delivery and commits
activation of the verified credential.

> **Ready to give**
>
> This card has been funded with 100 sats and 10 Red credits. Give it
> to Bob. He can tap at a participating online checkout to check the
> balance or pay. He can redeem the remaining value. The first valid
> claim wins, even if someone copied the card.
>
> **View receipt** · **Done**

Show the exact expiry and time zone. Explain that partial use does not extend it.
Keep Alice's receipt with the original amounts, fees, date and support
reference. It proves what she gave. It grants no access to Bob's current
balance, purchases, identity or claim status. Explain that the provider
can observe transactions. There is no giver override or sealed code.
[Claiming and optional same-card rewrite (059)](059-claim-a-gift-card.md)
are separate future actions for Bob.

## What OakGate must remember

The following states describe the proposed workflow. The server owns
the state. After a restart, timeout or sign-in, fetch it before offering
an action. A missing response is never evidence that an operation failed.

| Last confirmed state | Allowed next step | Safety rule |
| --- | --- | --- |
| Preparing | Resume the same request | Reuse saved Acorn material after interruption. |
| Prepared | Write a card or cancel | No payment, account binding or spending authority. |
| Write outstanding | Verify, replace or cancel | Revoke the old generation before replacement. |
| Verified | Review, fund, replace or cancel | Replacement clears verification and any quote. |
| Funding started | Check progress | Freeze the plan and credential. Block replacement, cancellation and a second debit. |
| Delivery uncertain or partial | Reconcile each asset or escalate | Keep the whole card inactive. Preserve every confirmed transfer. |
| Fully delivered | Finish activation | Retry activation alone if interrupted. |
| Ready | Return the original receipt | Never repeat payment or issue a second card on retry. |
| Cancelled or expired | Start a new gift | Reject late writes, approvals and retries against the closed gift. |

### Abandoned and interrupted gifts

- **Proposed pilot defaults** are one open gift per funder and a 24-hour
  deadline for unfunded drafts. Show the actual deadline in local time.
  Enforce the cap atomically, rate-limit new drafts and retain closed
  request keys to prevent replay. Decide retention and cleanup of unused
  relay material before launch. Cancellation does not erase relay history.
- **Before payment**, serialize cancellation, expiry, replacement and
  funding against the same gift. Revoke unfinished credentials and
  invalidate challenges on closure. Never expire a gift into cancellation
  once a transfer may have started.
- **During payment**, persist a separate transfer intent and stable
  reference for each asset before sending. Reconcile uncertain results
  against Acorn and recipient evidence. A submitted debit alone cannot
  activate the card. If Cash arrived but Clear is uncertain, show
  **Cash received · Checking Red credits**. Never resend Cash. Escalate
  unresolved or definitively failed partial gifts with a support reference.
  Define and rehearse a recovery or refund procedure before enabling funding.
- **Lost card after submission** requires controlled review. Never
  automatically refund, replace, reclaim or create a second funded wallet.
  For new [revocable allocations](075-revocable-allocations.md), disclose
  recall before funding and at handoff. The giver can explicitly revoke
  until redemption or expiry wins. Existing terms remain unchanged.

## Responsibilities and implementation order

**Phase 5C.4 — Wallet writing pilot.** Follow the [Android wallet bridge](049-android-wallet-nfc-milestone.md)
and [web-first architecture](050-web-first-native-capabilities.md). Keep
the UI and authentication in the hosted wallet. Negotiate a dedicated
gift write and read-back capability over the verified wallet origin channel.
An older read-only build cannot advertise this capability. Use only an
opaque request ID in the launch intent. Keep credentials out of URLs,
logs, analytics, clipboard and persistent client storage.

Bind each short-lived, single-use operation to the funder, session,
gift, purpose and credential generation. Validate the wallet session,
form token, binding and state on every mutation. A bridge greeting alone
cannot authorize issuance. Reject POS authorization at every gift step.
Use foreground NFC reader mode and handle cancellation, Android activity
recreation and channel loss. Read-back confirms matching bytes, never
exclusive possession of a copyable tag.

Add durable issuance state and wallet attribution without inventing a
terminal ID. Preserve existing terminal attribution and the personal
pairing verifier. That verifier activates on read-back, so gifts need
a separate verification path. Keep all unfinished cards unusable for
balance, payment, login, record access and claim.

**Phase 5E — Funding and activation.** Bind approval to the plan, exact
destination Acorn, credential generation, fees, totals and expiry.
Recheck under lock before recording the first transfer intent. Use the
existing Acorn adapter for wallet operations. Add durable per-asset
reconciliation and a controlled way to confirm incoming value for a
pending wallet outside ordinary inbox polling. Revision 0004 alone
cannot perform this workflow. Review schema constraints, runtime grants
and startup checks before supporting active unbound bearer wallets.
Commit activation, closure and receipt together after all deliveries
match. Keep the gift permanently unbound. Redemption moves
the remaining value to the recipient's personal wallet.

**Phase 5F — Checkout.** Allow only the gift's own available assets for
balance inquiries and payments. Never draw on Alice's wallet. Preserve
[personal card pairing through POS](058-wallet-holder-gift-card.md).
Keep the public flow disabled until all three phases pass together.

## Pilot acceptance checks

| Exercise | Required evidence |
| --- | --- |
| One Android phone without POS installed | Complete Cash, Clear and mixed gifts on blank cards. Verify exact mint, unit, fees and one Acorn per gift. |
| No NFC, older wallet, browser, POS credentials or wrong account | Give appropriate guidance or deny access. No unauthorized draft, write or debit. |
| Locked, undersized, occupied or swapped card | No unintended overwrite, funding or activation. Reject stale results after replacement. |
| Remove card mid-write, close Chrome, restart or sign in again | Resume the same gift. Verify before retrying. No default NFC takeover or misleading exit prompt. |
| Race cancellation, expiry, repeated approval and changed quotes | One valid transition. No debit after closure or against an outdated quote. |
| Interrupt each transfer and lose the activation response | Reconcile without duplicate debits. Block partial gifts. Recover the original receipt. |
| Tap before and after activation at a POS | Refuse early use. After activation check each balance, pay and reject overspending. |
| Repeat existing wallet and POS checks | Preserve personal balances, bindings, pairing, Send, record sharing and proof checks. |

The isolated Phase 5C rehearsal used synthetic funder balances, local
PostgreSQL and a local Spurline relay. It verified preparation, reload
and retry for the gift workflow. Physical writing, real settlement,
activation and checkout still require their own tests.
