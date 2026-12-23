# 081 — Direct Bluetooth Payments

**Cascade · Possibility · Proposed Android pilot**

A customer buys something at an OakGate point of sale by handing a Cashu
bearer token to the till over Bluetooth Low Energy (BLE). The merchant
receives the agreed amount in **Cash** or in a specific **Clear** credit.
The cashier sees **Paid** only after the merchant’s Acorn has redeemed the
token and OakGate has recorded the credit against this sale.

[Walk through a purchase at a market stall](direct-bluetooth-payments.md)

## What travels between the phones?

| Design | Bluetooth carries | What completes the interaction |
| --- | --- | --- |
| [077 · Nearby request](077-bluetooth-payments.md) | A reference to a payment request | The existing Lightning or Clear payment settles |
| [080 · SmartThing refill](080-smartthing-bluetooth.md) | An already issued Inference Credit token | The device acknowledges storage |
| 081 · Direct checkout | A sale offer and an encrypted bearer token | The merchant’s wallet confirms redemption and the sale receipt records payment |

An OakGate customer can already issue a token and a recipient can accept
one. This proposal joins those actions into a single checkout. The customer
never has to copy a token, display its QR code or choose its denominations.
For compatible Cash, the sale needs no Lightning invoice. For Clear, the
sale needs no separate Clear payment request. Both phones still need
network access for the pilot.

## At the counter

1. The cashier enters the price, selects Cash or a specific Clear balance
   and chooses **Pay by Bluetooth** alongside QR and NFC. OakGate creates
   a short-lived offer for that sale. Only this till starts advertising.
2. The customer opens **Pay nearby** in the Android wallet. The wallet
   verifies the offer with its trusted OakGate home and displays the
   merchant, till, price, unit, fees and total. Both screens show a short
   matching code. The customer checks the till and code, then taps **Pay**.
3. OakGate reserves the sale for this attempt before the payer’s Acorn
   issues one token. The wallet sends the protected token over BLE.
   The POS forwards it to OakGate for the merchant’s Acorn to redeem.
4. Both screens follow the same receipt. **Checking payment** means the
   cashier must wait. **Paid** means the merchant received the quoted net
   amount. Stop advertising and close the Bluetooth session.

Start with two signed Android apps on the same OakGate home. Offer
Bluetooth only when both the service and the relevant native capability
are available. Keep QR and NFC available through their existing flows.
Allow switching methods before issuance by closing the unused offer.
Once issuance starts, resolve that attempt before opening another payment
path for the sale.

## Quote the amount the merchant will keep

Use one compatible mint and one CashuB token per sale. The first pilot
supports exact settlement, with no change, cross-mint exchange, automatic
conversion or mixed tender. Acorn determines the proof selection and fees.
The customer approves the full debit in the selected unit.

| Tender | Required match | Illustrative checkout |
| --- | --- | --- |
| Cash | Merchant-approved mint, sat unit and supported keyset | For a 100 sat sale with a 1 sat redemption fee and a 1 sat issuance fee, issue 101 sats, debit 102 and credit 100. |
| Clear | Approved mint URL, CMU identifier and keyset ID | For 10 ImagineIF credits with zero fees, issue 10, debit 10 and credit 10. A different CMU with the same label cannot pay. |

These examples assume the stated fees. Calculate redemption cost from the
actual proposed proofs. If Acorn cannot guarantee the net amount, decline
the route before issuance. If terms change, obtain fresh approval before
debiting the payer. Never silently reduce the merchant’s proceeds.

## Keep the till receive-only

- Follow the [receive-only POS design](023-receive-only-pos.md). OakGate
  authenticates the terminal and binds the merchant wallet, till, sale ID,
  amount, asset, fee terms, expiry, single-use challenge and recipient
  encryption key to the offer. A terminal cannot substitute a destination
  or spend from the merchant’s wallet.
- Advertise only an opaque, temporary identifier. Scan in the foreground
  after a user action. Never select a till by signal strength or trust a
  Bluetooth name, arbitrary URL or matching code alone.
- Use a distinct checkout service and versioned messages. The SmartThing
  refill format is specific to its device and credit limits. Use the
  verified Android bridge and an authenticated encrypted channel. Seal the
  token for the merchant’s OakGate service, bound to the sale and attempt,
  so the till can relay it without retaining spendable proofs.
- Keep tokens out of advertisements, URLs, logs, clipboard, analytics and
  receipts. Protect recovery material at rest and limit its retention.
  Wallet key use, issuance, acceptance and wallet history stay with Acorn
  through OakGate’s wallet boundary.

## Recover one sale without charging twice

A bearer token can be copied. Sending bytes, acknowledging delivery and
checking that proofs appear unspent each fall short of settlement.
A mint swap gives the merchant fresh proofs. The original token may then
appear spent even when the merchant’s own redemption succeeded.

| Interruption | Required behaviour |
| --- | --- |
| Offer cancelled or expired before issuance | Close it without a debit. The cashier can offer another method. |
| Issuance started but its result is uncertain | Recover the original issuance from durable state. Block another withdrawal. |
| Token issued, connection lost | Retain the protected token and attempt. Check the receipt first. Resume only the same handoff if still authorized. |
| Merchant received the token, mint response missing | Recover the merchant’s original redemption. Show **Checking payment** until resolved. |
| Receipt recorded, final acknowledgement lost | Return the existing receipt to both parties. Never redeem again. |
| Invalid, pending or spent proofs | Check for an earlier matching redemption. Reject a definitive mismatch and hold uncertain outcomes for review. Never promise an automatic refund. |

Persist the attempt before issuance and the merchant’s protected submission
before redemption. Deduplicate by sale, attempt and proof set across
retries. Serialize competing submissions so only one can settle. Bind
the final receipt to the confirmed Acorn credit. Reconcile a crash between
that credit and recording the receipt. Offer expiry closes discovery and
new attempts. It must never erase an unresolved payment or imply that an
issued token is safe to spend again.

## What the pilot must prove

Keep the feature off by default. First demonstrate recoverable issuance
and redemption for each asset in isolation, including a crash immediately
after a successful mint swap. A read-only proof status check alone cannot
establish who redeemed a token.

Then test two Android phones with a small Cash sale and a Clear sale.
Compare the payer debit, mint fees, merchant credit and single receipt.
Repeat with two tills nearby, competing buyers, a wrong mint, a different
CMU, a copied token, an expired offer and a disconnect at each handoff.
Verify QR, NFC, ordinary token issuance and acceptance, and SmartThing
refills still work independently. Leave offline acceptance and cross-home
checkout for separate designs.
