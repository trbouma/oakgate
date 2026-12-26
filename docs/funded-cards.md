---
title: Funded Cards
description: See how a proposed NFC gift card could pay 15 Clear credits at a shop and carry the remaining 85 home.
---

# Funded Cards

**A physical object can possess purchasing power simply by holding a token.**

Imagine getting a gift card worth **100 community credits**. You spend
**15** at a market stall. The seller’s phone writes **85** back to the same
card. You leave with your change in your pocket, without opening an account
or carrying a phone.

!!! info "A proposed way to give Clear credits"
    OakGate’s [current gift card pilot](gift-cards.md) uses a separate wallet
    for each gift. Storing the credits directly on the card is a new design.
    Existing cards keep working as they do today.

## Are you giving funds or a wallet?

**Gifted funds** work like handing someone cash. The giver uses OakGate to
put a digital token on a writable card. The token contains spendable Mint
Notes. Whoever holds a usable copy can spend them at a shop that accepts
those credits. There is no separate wallet behind the card.

**A gift wallet with funds** works like handing someone a key. OakGate sets
up a separate wallet called an Acorn and puts credits in it. The card lets
the holder use that wallet. This is the approach for programs that need
rules such as a deadline for spending or a return of unused funds. Those
[return rules](062-gift-lifecycle.md) are still proposals.

## Where does the change come from?

| At the market stall | What happens to the credits |
| --- | --- |
| **Tap** | The seller enters 15. The phone reads the card’s 100-credit token. You check the price and expected change. |
| **Make change** | Clear, the mint that issued the credits, replaces the 100-credit token with two new tokens worth **15** and **85**. The old token stops working. |
| **Pay the seller** | The seller’s wallet accepts the 15-credit token and confirms payment. |
| **Take your change** | The phone writes the 85-credit token to your card and reads it back. Wait for confirmation before leaving. |

The shop needs an internet connection. The card needs no battery. If you
spend the full balance, the seller’s wallet accepts the whole token and the
till marks the card empty.

## What if you lift the card too soon?

The seller could receive payment before your change reaches the card.
The till would need to save the unfinished sale securely and let you
return to it using a private recovery reference. If the screen says
**Change pending**, the cashier should resume that sale and check the
card before writing anything. You should never have to pay another 15
credits to get your 85 back.

## Could you move the 85 credits into your wallet?

Yes, under this design you could import the token into OakGate. Your wallet
would exchange the notes for fresh ones. Once that succeeds, the old card
can no longer spend them. You keep the 85 credits in your own wallet.

## When would you choose a Funded Card?

Think of a small, unconditional gift. An ordinary card can be copied. If
someone spends a copy first, the original can no longer spend those notes.
The giver cannot recall the funds, and a lost card may mean lost credits.

The shop’s reader also sees the whole token, and the mint can recognize the
notes it prepares. A wallet can keep the secrets of its next notes private
from the mint. [See what the mint can learn](https://trbouma.github.io/clear/mint-note-privacy/).

[Read proposal 087](087-funded-cards.md){ .md-button .md-button--primary }
[How Clear splits a token](https://trbouma.github.io/clear/token-splitting/){ .md-button }
