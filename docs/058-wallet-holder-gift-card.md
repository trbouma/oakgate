# Create and fund a gift card from an existing wallet

**058 · Proposed use case · Not yet available**

As an OakGate wallet holder, I want to use my Android phone to create and fund a
new NFC card and hand it to someone who can spend it without first creating
an account. I want the card to spend only the value I gave it.

**All Alice needs is the OakGate Android wallet, an internet connection
and a compatible writable NFC card.** She can do this at home. She needs
no POS app, merchant account, second phone or terminal pairing.

## Pair a personal card or provision a gift card?

Both actions can start with a blank NFC card. The difference is which
wallet the card can spend from.

| Action | Who does it | Result |
| --- | --- | --- |
| **Pair a card** (available today) | The POS starts pairing. The signed-in holder approves it in OakGate. The POS writes and verifies the card. | The card uses the holder’s existing Acorn. Pairing creates no new wallet and transfers no funds. |
| **Create a gift card** (proposed) | The signed-in holder uses the Android wallet to request a new Acorn, write and verify the card, and approve funding. | The card spends only from the separate gift Acorn. |

Only the Android wallet may initiate and complete gift provisioning.
OakGate must reject requests made with POS credentials at every issuance
step, even if the terminal knows the gift request ID. A POS cannot take
over an interrupted gift. It can accept the activated card at checkout.

## Alice gives Bob 10,000 sats

Alice has 50,000 sats in OakGate. In the Android wallet she opens
**Gifts → Create Gift Card**,
chooses **Cash**, and enters **10,000 sats**. Bob does not need to be present.
Alice does not need his name, email address, phone number or wallet address.

OakGate creates a separate hosted Acorn for the gift. The card carries a
credential for that Acorn. The funds stay in the Acorn. Alice's existing
cards continue to use her personal wallet.

| Balance | Before | When the card is ready | After Bob spends 2,500 sats |
| --- | ---: | ---: | ---: |
| Alice's wallet | 50,000 | 40,000 | 40,000 |
| Gift Acorn | — | 10,000 | 7,500 |

This example assumes zero fees. The table illustrates both wallets for the
reader. Alice sees her own payment receipt and has no ongoing access to
Bob's balance or purchases.

## The experience in Alice's wallet

1. **Start a gift.** Alice signs in with her usual OakGate account. OakGate
   offers separate choices for creating a gift and pairing a card to her
   personal wallet. Before creating anything, the app checks that native
   writing is available and NFC is on. It explains that the recipient will be
   able to spend the gift without signing in.
2. **Choose the value.** Alice enters the amount the recipient should
   receive. OakGate shows the funding source, available balance, fees,
   total debit, expiry and loss terms. If the total exceeds her available
   funds or the pilot limit, Alice can revise the amount before continuing.
   Explain that anyone with the card or a copy could spend or claim
   first. No separate code is needed.
3. **Prepare the gift.** Alice confirms creation of a separate Acorn.
   OakGate saves the request so she can resume it. It prepares the Acorn
   without creating a recipient login or giving Alice a second managed
   wallet. No funds have moved.
4. **Write and verify.** Alice taps **Write card** and holds the card
   against her phone. The wallet warns before overwriting existing data
   and refuses to replace a recognized active OakGate card. Android writes
   the gift credential, then reads it back. OakGate checks that the result
   matches this gift. Alice sees **Card verified — awaiting funding**.
   The card cannot spend yet.
5. **Approve the transfer.** Back in the same wallet, Alice reviews the
   verified gift, amount, current fees and total debit. She taps **Fund
   card**. OakGate rechecks her authorization, balance and the verified
   credential. A changed quote requires fresh approval. Writing or reading
   the tag alone can never authorize a transfer.
6. **Hand it over.** OakGate confirms receipt in the gift Acorn, activates
   the verified card and closes the issuance request. Only then does the
   wallet show **Ready to give**. Alice keeps her payment receipt and
   gives Bob the card.

If Alice has an older app or NFC is off, explain how to update the wallet
or enable NFC. If she has already started a gift, let her resume the same
request after signing back in. Never require a POS app to finish it.

## What Bob can do

Bob can tap at a participating online POS to check his balance or pay a
specific merchant receipt. He needs neither an app nor a registered account.
A request for more than the available gift balance must fail. OakGate must
never draw the difference from Alice's wallet.

The tag is copyable. Anyone with a working copy could spend or claim
first, even while Bob holds the card. The provider can observe transactions.
Explain these risks before Alice funds it and at handoff.

Bob can [redeem the remaining value](059-claim-a-gift-card.md) into
a new or existing personal Acorn. The first committed claim revokes
every copy. After delivery he can rewrite the same card with a fresh
personal credential. Skipping the rewrite leaves redemption complete.

For a [returnable gift](062-gift-lifecycle.md), a first successful purchase
or committed redemption before expiry ends return eligibility for every
asset. Alice can track the gift in [Gifts](063-gifts.md) without seeing
Bob's purchases or registration.

## If something goes wrong

| Situation | Expected result |
| --- | --- |
| Alice closes the app or repeats a request | Resume the same gift and show its last confirmed state. Do not create another Acorn or repeat a transfer. |
| The wrong card is tapped or read-back fails | Keep the card inactive and block funding. Invalidate the old credential before replacing it. |
| Alice cancels before a transfer starts | Invalidate the unfinished card and close the request without a debit. |
| The transfer outcome is uncertain | Show **Checking payment**. Block cancellation, resubmission and handoff until OakGate reconciles the transfer. |
| Activation succeeds but the response is lost | Return the original receipt and ready status on retry. |
| The card is lost after funding | Hold for controlled review. Do not automatically refund Alice or create a second funded wallet. |

## How the phone and OakGate work together

The [Android wallet pilot](049-android-wallet-nfc-milestone.md) already
opens OakGate in a Chrome Custom Tab and reads cards. The proposed update
adds a dedicated gift write and read-back command. OakGate keeps the
existing authentication, gift status, Acorn custody and transfer approval
on the server. The native Android component handles the physical tag.

Bind each short-lived write request to the signed-in funder, gift and
expected credential. Send only an opaque request ID in the Android intent.
Use the verified wallet message channel for the credential and read-back
result. Reject stale, replayed or mismatched results. Keep credentials
out of URLs, logs, receipts and persistent phone storage. The phone
never needs the gift Acorn's recovery material.

The [POS writer](047-android-pos-nfc-milestone.md) provides reusable NFC
code. Sharing code does not grant either app the other app’s permissions.

Verify all three cases before release.

- Complete the gift flow on a phone with no POS app installed.
- Attempt to create, resume, write, verify, fund or activate a gift using
  only POS authorization. Each attempt must fail without changing the
  gift, creating a wallet or moving funds.
- Pair a personal card through the POS with the holder’s approval. Confirm
  the original wallet and its balance are unchanged and the card works.

## Scope for the first implementation

Support Cash alone, Clear credits alone, or both in the same gift. Keep
a separate amount for each Clear mint and unit. Activate only after every
approved transfer is confirmed. Adding funds to a card after handoff is a
separate use case and must not give the sender ongoing management rights.

**Phase 5C ends at preparation.** A successful test should produce one
independently initialized, unfunded Acorn for a repeatable request. Its
custody record must remain pending and unavailable for ordinary use.
The funder's balance, existing bindings, personal cards and recovery access
must remain unchanged. There is no recipient session, public handle or
card spending authority.

### Changes needed before the pilot

- **5C — Provisioning.** [Wallet preparation](060-wallet-provisioning.md)
  adds an encrypted draft that requires no terminal. The internal service
  is disabled by default. It creates no card or transfer.
- **5D — Android wallet writing.** Add the native write and read-back flow.
  The current `nfc_cards.terminal` field is also mandatory. Record the actual
  source of a gift credential while retaining terminal attribution for
  existing personal cards. Keep gift verification separate from the
  ordinary POS verifier, which activates on read-back.
- **5E — Funding and activation.** Require Alice's approval in the wallet
  and confirmed delivery before the card becomes spendable.
- **5F — Checkout.** Test Bob's balance inquiry and payments at a POS.
  This is the first step that involves a POS. Claiming belongs to Phase 6.
