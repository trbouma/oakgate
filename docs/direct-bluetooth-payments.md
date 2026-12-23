---
title: Paying by Bluetooth
description: Follow a proposed OakGate checkout where two nearby phones exchange Cash or Clear credits and the merchant confirms payment.
---

# Paying by Bluetooth

Imagine buying lunch at a busy market. The stall accepts **10 ImagineIF
credits**. There are three tills within reach, and you want to pay the one
in front of you without lining up a camera or finding a card.

**This is a proposed OakGate checkout.** Bluetooth payments are still in
design. Today’s QR and NFC options stay in place.

## How would I pay?

1. **The cashier** chooses 10 ImagineIF credits and taps **Pay by Bluetooth**.
2. **You** open **Pay nearby** in OakGate Wallet. Check the stall name,
   compare the short code on both screens and review the total, including
   any fees. Tap **Pay**.
3. **Your wallet** creates a digital token for the purchase and hands it
   to the till over Bluetooth. The merchant’s wallet exchanges it for
   fresh credits at the mint.
4. **The cashier** sees **Paid** once the merchant’s wallet has received
   the 10 credits. You can both see the result.

## Could I pay in Cash?

Yes, if the stall accepts Cash from a mint your wallet uses. The price
would appear in satoshis. Your phone could hand over a Cash token directly,
so the till could skip creating a Lightning invoice. With Clear, the
wallet checks the exact credit programme the stall accepts, even if two
programmes use the same name.

## Why wait for the mint?

Think of a token as a digital banknote. Anyone holding a copy could try
to spend it. The mint checks that it can still be spent and exchanges it
for fresh value the merchant controls. That’s why the proposed checkout
needs both phones online, even when they’re inches apart.

**If Bluetooth drops after you tap Pay, check the original sale.** The
phones may have finished the handoff before either screen updated.
While the till says **Checking payment**, wait for the result before
trying another way to pay.

[Read the design for Direct Bluetooth Payments (081)](081-direct-bluetooth-payments.md)
