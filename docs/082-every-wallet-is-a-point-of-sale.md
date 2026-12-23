# 082 — Every Wallet Is a Point of Sale

**Cascade · Possibility · Existing wallet capabilities and proposed extensions**

A wallet holder can quote a price, show a payment request and check that the
money arrived. Those three actions make **Receive** a personal point of sale.
The owner can sell a repair, collect a contribution or settle a shared expense
using the same wallet they use to pay others.

[Follow a five-credit repair at a community workshop](personal-point-of-sale.md)

## One repair, two ways to collect

Suppose a mechanic agrees to fix a puncture for five ImagineIF credits.
The next step depends on what the customer already has.

**The mechanic requests payment.** The mechanic selects the ImagineIF balance
in Receive, enters five and shows the request QR code. The customer scans it,
checks the terms and pays. The mechanic follows that request to confirm
receipt. For a price agreed in sats, the same screen creates a Lightning invoice.

**The customer already holds a token.** The mechanic opens Scan and reads the
customer’s Cashu token from a QR code or the clipboard. The mechanic reviews
the amount, unit and mint before accepting. Acorn redeems the token and the
mechanic checks the resulting credit. No invoice is needed for this exchange.
A standalone token import does not automatically settle a separate open request.

In the first case the QR code tells the customer **what to pay**. In the
second it contains **value someone can spend**. A request can be shared with a
payer. A bearer token should go only to its intended recipient.

## What OakGate supports

| Entry point | What crosses the boundary | Availability |
| --- | --- | --- |
| Wallet · Receive | Lightning invoice for Cash or a request for a specific eligible Clear balance | Available in the web wallet and Android app |
| Wallet · Scan | Cash or Clear bearer token by camera or paste, subject to mint and wallet checks | Available separately from Receive |
| Wallet · Receive via Bluetooth | One Clear Brazil Inference Credit from CrowPanel Chatterbox | Wallet 0.9 Android pilot. Physical handoff testing pending |
| OakGate POS | A customer pays a merchant request by QR or an authorized NFC card | Existing merchant workflow |
| Wallet · Personal checkout | General nearby Bluetooth payments, NFC collection and shortcuts to scan or paste a token from Receive | Proposed |

The [SmartThing Float](https://github.com/trbouma/smartthing/blob/main/docs/003-the-float.md)
illustrates a third starting point. A nearby device offers a credit from its
own allowance. The recipient chooses whether to collect it. The panel retains
the encrypted delivery until OakGate confirms redemption to that wallet.
This demonstrates the receiving role without requiring the recipient to set a price.

## When does a wallet need a separate till?

The mechanic can take payment on a personal phone. If a volunteer takes over
the front desk, handing over that unlocked phone would also expose the
mechanic’s balances and spending controls. Activate a dedicated OakGate POS
terminal for the volunteer instead. The owner can revoke the terminal and the
same Acorn still receives the funds.

| Decision | Personal Receive | Dedicated OakGate POS |
| --- | --- | --- |
| Who operates it? | The signed-in wallet holder | A person using an activated terminal |
| Who receives the credit? | The holder’s connected Acorn | The merchant Acorn bound to the terminal |
| What authority is necessary? | The owner uses their own wallet session | The terminal can collect for its bound recipient. It cannot spend the merchant’s balance |
| Where does it fit? | A personal sale or occasional collection | Staffed counters, multiple tills and controlled access |

A customer’s authorization to debit a presented card is separate from the
terminal’s authority to collect. See [023 — POS authority and receiving](023-receive-only-pos.md).

## Design direction for Receive

Keep the existing amount and QR workflow available in a browser. A future
Receive page could also let the holder choose **Accept a token**, **Tap a
card** or **Receive nearby** when supported. Offer only the methods the current
device, wallet and service can complete. A person holding a token should be
able to present it without first creating a Lightning invoice.

For a payment tied to a sale, preserve five rules.

1. **Fix the recipient and terms.** Bind the sale to the receiving wallet,
   amount and accepted asset. Match Clear by mint, CMU and keyset. A shared
   display name does not make credits interchangeable.
2. **Show the net amount.** Account for fees before asking the payer to
   approve. Never silently substitute a different credit or accept a shortfall.
3. **Separate delivery from settlement.** A scan, tap, Bluetooth acknowledgement
   or payment detection may precede wallet credit. Show **Paid** only when the
   receiving Acorn has confirmed the agreed credit for that sale.
4. **Recover the original attempt.** Once value may have moved, resume the
   same receipt. Resolve an uncertain result before offering another way to
   pay. A copied token or repeated acknowledgement cannot create a second sale.
5. **Keep custody and authority separate.** Acorn handles token acceptance
   and wallet history. OakGate coordinates the interaction. Never expose
   bearer tokens in URLs, analytics or logs, or turn the owner’s session into
   a staff credential.

## What would establish feasibility?

Test a Cash sale and a Clear sale with two wallets. Repeat with a wrong credit
programme, a spent token, a missing Android connection and a lost receipt.
Verify one credit per successful sale, no false paid indication, no duplicate
on retry and continued access to browser QR checkout. Verify separately that
a staff terminal cannot redirect receipts or spend merchant funds.

This brief introduces no new payment permissions or settlement protocol.
[020 — Scan and Receive](020-scan-and-receive.md) describes the existing entry
points. [077 — Nearby requests](077-bluetooth-payments.md) and
[081 — Direct Bluetooth Payments](081-direct-bluetooth-payments.md) explore
the distinction between conveying a request and delivering a bearer token.
