---
title: How OakGate gift cards work
description: Follow a gift from a donor’s wallet to a shop counter and see what happens to the balance left at the deadline.
---

# How OakGate gift cards work

Imagine giving someone a card they can tap to buy groceries, even if
they have no phone or OakGate account. You choose how much to give.
They can spend from that gift without gaining access to your wallet.

!!! info "Where the pilot stands"
    The Android wallet can prepare, write, verify and fund a card.
    The pilot has tested Cash and Clear purchases at the point of sale.
    [Adding funds by NFC](two-way-payments.md) also worked for both balances in the pilot.
    Moving the balance into a personal wallet and automatically returning
    leftovers are planned features.

This is a **gift wallet with funds**. The card gives the holder access to
a separate Acorn. For **gifted funds** carried directly on a card, see the
[Funded Cards proposal](funded-cards.md).

A gift is one example of an **Allocation Card**. A friend could add
funds to a spendable gift, while a volunteer collecting donations would
need a card that only accepts money. [See how the rules differ](073-allocation-cards.md).

## One card, two balances

Suppose a community group gives Sam a card for 30 days. It carries
**100 sats** in Everyday Funds (Cash) and **10 Community Credits** (Clear).
Sats are small units of bitcoin. Participating shops can accept the
community’s credits separately.

| Sam’s first day | Cash | Community Credits |
| --- | ---: | ---: |
| Starting gift | 100 sats | 10 credits |
| Bus fare | −40 sats | — |
| Groceries | — | −3 credits |
| **Left on the gift** | **60 sats** | **7 credits** |

*Illustrative amounts. The example assumes no fees.*

The cashier enters the amount and selects **Pay by NFC** as usual.
Sam taps the card. The gift wallet pays the same request shown on the
checkout screen. The cashier waits for **Received**. There is no separate
gift checkout or sign-up step.

## What happens on day 30?

**Spending once keeps the purchase settled. It doesn’t extend the gift.**
Under the proposed rules, Sam has two choices for what remains.

- **Keep it.** Before the deadline, Sam opens or signs in to a personal
  wallet and confirms redemption. Once transferred, the 60 sats and 7
  credits are Sam’s to keep beyond day 30. Signing up alone is insufficient.
- **Leave it on the gift.** At expiry the card stops working. After any
  pending payments settle, the group gets the remaining 60 sats and 7
  credits back to use again. The bus fare and groceries stay paid.

If Sam spends everything, there is nothing to return. OakGate would
close the empty gift once all payments are settled.

## What if the card is lost or reused?

Treat the card like cash. Someone with a working copy could spend first
or be the first to redeem it. Rewriting the card cannot erase other
copies. The balance belongs to a separate digital wallet, so overwriting
the card also cannot refund the giver.

After redemption, the proposed design would let Sam pair the same card
with a personal wallet using a new credential. Old copies of the gift
card could never open that wallet.

## Why this matters for community programs

A relief agency could offer immediate help while giving recipients time
to decide whether to open a wallet. OakGate keeps track of which wallet
funded each gift so it can direct a return. That record gives the agency
no personal shopping history. Large-scale distribution is still a proposal.

[Explore the choices in The bus home on day 45](user-experiences/bus-home.md){ .md-button }

[Read milestone 074 and the live pilot results](074-two-way-allocation-cards.md)
