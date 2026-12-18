# Redeem a gift card into a personal wallet

**059 · Revised 15 December 2026 · Preferred Phase 6 design · Proposed**

Bob received 10,000 sats and 100 Red credits. After spending 2,000 sats
and 20 credits at checkout he decides to register. With zero fees, his
personal wallet receives 8,000 sats and 80 Red credits. He keeps his
personal wallet's identity and sees the incoming transfers. He never
inherits the gift's recovery phrase or earlier purchases.

**Claiming means redeeming the remaining value.** This replaces the
earlier proposal to bind the gift Acorn to Bob's account. The gift stays
unbound for its entire life. A purchase leaves the remaining balance
available only until expiry. A valid redemption locked before the deadline
ends bearer use and protects the transfer even if settlement finishes later.
See [expiry and returns](062-gift-lifecycle.md).

## Choose the destination

| Bob's situation | What OakGate offers |
| --- | --- |
| New to OakGate | Register through the usual sign-in, then create a personal Acorn with its own keys and recovery guidance. |
| Signed in without a wallet | Complete normal wallet setup. Resume pending setup before continuing. |
| Already has a personal wallet | Show the existing wallet for confirmation. Redeem multiple gifts into it, one at a time. |
| Binding missing unexpectedly, conflicted or unavailable | Stop for investigation. Never replace an existing wallet or infer ownership from email. |

Setup is separate from redemption. Abandoning a claim leaves Bob's personal
wallet intact. Registering or tapping does not reserve a gift, extend the
deadline or remove return eligibility.

## Gifts → Redeem Gift Card

1. Explain the terms before sign-in. An ordinary NFC card is copyable.
   Anyone holding a working copy, including the giver, could win. Use small
   gifts. There is no sealed code. POS checkout and balance taps cannot
   initiate redemption. A browser can direct Bob to the Android wallet.
2. With a ready personal wallet, request a deliberate native read. Bind a
   short-lived, single-use challenge to this session, account, destination,
   gift and credential generation. Validate the active gift on the server.
   Rate-limit attempts. Keep credentials out of intents, URLs, logs and receipts.
3. Review the destination, remaining balances by mint and unit, fees,
   expected net amounts, deadline and custody terms. Require fresh
   authentication and explicit consent. Requote on any change. A zero
   balance needs no transfer. Offer explicit closure of an empty eligible
   card only after checking for unsettled value.
4. Show **Redeeming** until all assets arrive. Recover the original operation
   on reconnect. Offer a support reference if delivery is uncertain.
5. Show **Redeemed** and the personal wallet's receipt. Bob can review his
   recovery options and optionally reuse the plastic.

> **Redeem into your personal wallet?**
>
> You'll receive 8,000 sats and 80 Red credits. Fees are zero. As soon
> as you confirm and OakGate accepts your request, this gift card and
> every copy will stop working. Transfers can take time.
>
> **Redeem gift** · **Keep using the card**

## First valid claimant wins

Serialize confirmation with checkout, incoming payments, expiry, replacement,
[originator revocation](075-revocable-allocations.md) and competing claims.
Reject confirmation if a return decision has already frozen the gift. Under lock recheck the server deadline, current credential,
destination binding, reviewed balances and fees, session, consent and
unsettled payments. If a purchase or contribution is unresolved, wait for its outcome and
refresh the review. Never spend the same value twice.

In one database transaction consume the challenge, fix one winning personal
wallet, revoke every bearer credential and outstanding challenge, and record
the immutable redemption and per-asset transfer intents. Roll back all of
these changes on failure. **The commit decides the winner.** Transfer workers
run afterward. A crash or partial delivery never reopens the contest or
redirects funds to the giver. A changed destination binding requires review,
never automatic rerouting.

The winner can resume by authenticated operation reference even after card
revocation. Other claimants get a generic unavailable result. Alice receives no
claim notification or personal wallet details. The provider can still observe the transfers.

Use the [shared settlement and retirement process](062-gift-lifecycle.md).
No account key ever points to the gift owner. No gift keys, handles, records
or history are imported into the personal wallet. Existing cards, balances
apart from confirmed credits, and authentication bindings remain intact.

## Optional second tap

After successful redemption offer **Use this card with my wallet** or **Done**.
Authenticate the winning wallet holder and check the retired credential
against this redemption before asking permission to overwrite. The old
credential alone grants no authority. Refuse an unrelated active card.

Write a fresh inactive personal credential for the **destination** wallet,
verify the read-back on the server and then activate it. Card login remains
a separate opt-in. Revoke unfinished credentials before retrying. A lost,
locked or removed card leaves redemption complete. Bob can use normal
personal pairing later. Copies of the old credential never work again.

## Acceptance tests

Race two copies, a debit and expiry. Verify one disposition across restart,
including lost confirmation responses and partial Cash or Clear settlement.
Exercise new, existing and pending accounts, several gifts to one wallet,
a changed quote, a failed rewrite and a skipped rewrite. Confirm that
an existing wallet keeps its original identity and history, old copies
fail, and a personal card cannot redeem another wallet.
