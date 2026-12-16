---
title: The bus home on day 45
description: A proposed 30-day earthquake relief voucher lets families pay for essentials now and move the rest into a personal wallet for later.
hide:
  - toc
---

# The bus home on day 45

**Maya’s relief voucher expires in 30 days. The first bus back to her village runs in 45.** Can she save the fare?

[![A red bus crosses a mountain valley. Maya moves her balance to a wallet on day 12, the voucher expires on day 30, and she rides home on day 45.](../assets/user-experiences/bus-home.svg)](../assets/user-experiences/bus-home.svg){ .oakgate-experience-image }

*An illustrative story about a proposed OakGate feature. The people, amounts and dates are fictional. The current pilot writes and verifies unfunded cards.*

## Day 1 · Food and a safe place to stay

After an earthquake, an aid agency gives 2,000 displaced households a tap card. Each household receives **50,000 sats** in Cash and **100 local Clear credits**. Sats are units of bitcoin. Participating grocers and pharmacies also accept the local credits.

Maya taps her card to pay 20,000 sats for transport to a relative’s home and 40 credits for groceries. The shops have connected checkout terminals. She needs neither a phone nor an account to pay.

Like a coupon, the card has an expiry date. The relief worker writes the exact deadline on Maya’s handout, along with an address where she can get help. Then he explains the choice that matters for her journey home.

> You can spend from the card for 30 days. If you want to save what’s left, move it into your own wallet before the deadline. Just opening an account or using the card once won’t do that.

## Day 12 · What happens to the rest?

Maya has **30,000 sats and 60 credits** left. Compare her options below. The example assumes no fees.

<fieldset class="relief-choice">
  <legend>What does Maya do before day 30?</legend>
  <input type="radio" id="relief-save" name="relief-path" aria-controls="relief-saved" checked>
  <label for="relief-save">Redeem into her wallet</label>
  <input type="radio" id="relief-wait" name="relief-path" aria-controls="relief-returned">
  <label for="relief-wait">Leave it on the gift card</label>
  <div class="relief-outcomes" aria-live="polite">
    <div id="relief-saved">
      <strong>Maya keeps 30,000 sats and 60 credits.</strong>
      <p>She signs in, taps the card and confirms the transfer before expiry. Once the funds reach her personal wallet, the agency’s deadline no longer applies. She can save the fare.</p>
    </div>
    <div id="relief-returned">
      <strong>The agency gets back 30,000 sats and 60 credits.</strong>
      <p>At expiry the card stops working. After outstanding payments settle, the agency can distribute the remaining aid again. Maya’s earlier purchases stand, but the card can’t pay her fare on day 45.</p>
    </div>
  </div>
</fieldset>

Maya chooses to redeem. At the staffed relief desk, she opens a personal OakGate wallet, checks the amounts and confirms the transfer. If a transfer is delayed, OakGate honours the claim it accepted before the deadline.

## Day 45 · Same card, different wallet

Maya boards the bus and taps the same piece of plastic. After the transfer, she chose **Use this card with my wallet**. OakGate replaced the gift credential on the card with a new one for her personal wallet. Copies of the old gift card cannot access it.

Reusing the card was optional. **Redeeming the balance is what made it hers to keep.** She could have left the card at home and still kept the money in her wallet.

## What the agency gains

A deadline makes stockpiling unused cards less attractive. It also gives families a way to save for later without buying things they don’t need today. Someone can still pass on a card or collect several before expiry. The agency handles duplicate distribution at handoff and offers help to people who lack connectivity or a phone.

The agency can plan its next round using confirmed returns, including the unspent portion of partially used gifts. It can review totals for each asset without a list of Maya’s purchases.

[See the campaign example and return calculations →](../068-gift-campaigns.md#what-comes-back-to-the-donor){ .md-button }

[How redemption and card reuse would work](../059-claim-a-gift-card.md) · [What the Android pilot supports today](../067-android-gift-nfc.md)
