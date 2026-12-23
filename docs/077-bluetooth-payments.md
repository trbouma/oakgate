# 077 — Bluetooth Low Energy for wallet and POS payments

**Cascade · Possibility · Proposed Android experiments**

Could two people pay each other without lining up a camera or exchanging
addresses? Could a cashier offer the same experience at a crowded counter
without sending the customer to the wrong till?

**Use Bluetooth Low Energy (BLE) to find a payment request.** The
receiving phone advertises while its user asks to be paid. The paying
phone scans only when its user chooses **Pay nearby**. OakGate resolves
the request, shows the terms and requires a separate confirmation.
The receiver checks the original receipt.

Start with two Android devices on the same OakGate home, both online.
This proposal adds no permissions to installed apps and changes no live
payment routes.

For a separate proposal where the phones exchange a bearer token, see
[081 — Direct Bluetooth Payments](081-direct-bluetooth-payments.md).

## Two ways to try it

### Wallet to wallet

Mina owes Ruth 500 sats for lunch. Ruth opens **Receive**, enters
500 sats and chooses **Share nearby**. Her phone shows a short comparison
code, *MAPLE 42*. Mina opens **Pay nearby**. She sees two offers in the
café and picks the code Ruth reads aloud.

Mina checks Ruth’s receiving identity, 500 sats and the applicable fee
terms on her own phone. Only then does she confirm. Ruth watches her
own receipt. Neither phone has to stay within Bluetooth range while the
payment settles.

Try the same exchange with five ImagineIF credits. Ruth chooses the
credit first. Mina must be able to pay that exact issuer and unit. If
she has a different credit with the same label, explain the mismatch.
Never substitute another credit or switch to Cash silently.

### Wallet to point of sale

A cashier enters an amount and sees **Show QR**, **Pay by NFC** and,
on a capable terminal, **Pay nearby**. Entering an amount or opening the
chooser creates no invoice. Once the cashier chooses Nearby and the
device is ready, the POS requests one sale through its signed terminal
session. The customer compares the code on the till and their phone,
checks the merchant, amount and asset, then approves in their wallet.

If discovery fails, the cashier can show the QR for the **same sale**.
If a card is used instead, stop advertising and retain the same receipt.
If a payment may already be under way, show **Checking payment** and
hold off on another attempt. The cashier relies on the terminal’s own
receipt, never a customer’s screen or a Bluetooth acknowledgement.

A passive NFC card cannot advertise this offer. Keep the existing NFC
checkout for people carrying only a card.

## Reuse the payment paths

| Responsibility | Existing OakGate path | Proposed addition |
| --- | --- | --- |
| Wallet receiving | [Receive](020-scan-and-receive.md) stores a request for the signed-in wallet. | Publish a short-lived reference to the existing ticket. A retry must find the same ticket. |
| POS receiving | [Receive-only POS](023-receive-only-pos.md) ties the amount and asset to a terminal request key. | Add Nearby to the method chooser. Reuse the key and persisted receipt across retries and method changes. |
| Cash | The receiver creates a fixed-amount Lightning invoice. | Resolve the same invoice and check its amount, network and expiry. |
| Clear | The receiver creates a supported Clear payment request. | Inspect it through Acorn. Verify the recipient, request ID, mint, unit, amount and fees. Respect existing restrictions on instance-only credits. |
| Wallet paying | `app/send.py` reviews scanned requests and records a prepared payment. | Feed the resolved code into the same review logic. Bind confirmation to the offer, receipt and prepared payment. |
| Completion | `app/receive.py` and `app/pos_receiving.py` report receipt progress. | Resume the original status check after disconnection or restart. Distinguish detection, completion and uncertainty. |

For the first experiment, use a receiver-selected amount. A sender
choosing the amount after discovering a person would require a different
consent and request flow. Keep address-based sending available separately.

## What crosses the air

1. **Publish.** The authenticated receiver asks OakGate to share an owned,
   pending receipt. The server creates a random 128-bit reference and a
   human-readable comparison code. Bind them to the home, receiver, terminal
   when applicable, request digest, amount, asset, expiry and generation.
   Use a proposed 60-second lifetime, always bounded by the underlying
   request. Reopening discovery rotates the reference for the same receipt.
2. **Advertise.** The receiver acts as a BLE peripheral and GATT server.
   Advertise one OakGate service UUID while the sharing screen is visible.
   A read-only GATT characteristic exposes a one-byte protocol version
   and the 16-byte reference. This keeps the reference out of the small
   legacy advertisement. No device name, wallet identifier, invoice,
   card credential, balance, amount or key belongs in the advertisement.
3. **Discover.** The payer acts as the central and GATT client. Filter
   by service, bound the number of candidates, read only the expected
   characteristic and disconnect. Reject unknown versions and malformed
   lengths. The native bridge returns the reference to the originating
   wallet page. Never follow a URL supplied by a nearby device.
4. **Resolve.** Submit the reference in an authenticated HTTPS request
   body to the payer’s configured OakGate home. Rate-limit lookups and
   reveal only the comparison code and minimum selection details until
   the payer chooses an offer. Never expose an account directory. Expire
   mappings quickly and exclude raw references from logs and analytics.
5. **Review.** Resolve the exact stored request server-side. Show the
   receiving account or merchant label and its verification status,
   comparison code, amount, precise asset and fees. A Lightning invoice
   alone does not establish the shop’s identity. Fail closed on a mismatch
   or unavailable receiver binding. The payer can always cancel.
6. **Confirm.** Recheck session, sender, recipient, terms, deadline,
   receipt state and offer generation under lock. Consume the payer’s
   single-use approval, persist the winning attempt and stop new discovery.
   Dispatch through the ordinary wallet service after commit. Acorn
   retains all user-key operations.

Anyone in range could read, copy or relay a reference. Treat it as
public. The comparison code helps people select the right request.
It proves neither physical proximity nor the payee’s identity. Never
select a recipient automatically by signal strength, device name or
first response. A shared service UUID can reveal that OakGate is in use.
Avoid background advertising, saved peer histories and stable identifiers.

## One receipt, several ways to pay

**Discovery never reserves money.** Two customers may inspect one offer.
Only one OakGate-controlled payment attempt may win the receipt. A
sender’s duplicate-request check alone cannot arbitrate between wallets.

- Add a durable receipt-level check shared by Nearby and the existing
  [card checkout](070-pos-gift-payments.md). Include same-home QR payments
  when the original request can be matched. Bind a stable attempt ID
  before dispatch and return its status on duplicate confirmation.
- End sharing on cancellation, timeout, navigation, backgrounding or
  terminal revocation. Invalidate old offers and unsubmitted reviews.
  Stopping discovery cannot cancel a dispatched payment or invalidate
  an invoice someone has already copied.
- For a proven pre-dispatch failure, release the attempt and allow a
  fresh review if the original request is still payable. On a timeout
  after possible submission, block competing attempts, reconcile the
  original operation and show the unresolved state on both sides.
- A third-party QR payer can bypass OakGate’s local lock. Check the
  receiver before changing methods. Test external settlement races
  separately for Lightning and Clear. Where duplicate acceptance cannot
  be ruled out, disable concurrent routes for the pilot and send
  conflicting receipts to review. Never promise exactly-once settlement
  across independent payers.

## Android and browser boundaries

Follow the [web-first architecture](050-web-first-native-capabilities.md).
Reuse the verified origin and private message channel from the
[wallet](049-android-wallet-nfc-milestone.md) and [POS](047-android-pos-nfc-milestone.md).
Add a versioned capability handshake, separate scan and advertise
commands, a random correlation ID, deadline and explicit cancellation.
Keep references out of launch intents. Restrict each command to its
approved page and role. POS can advertise only. Revalidate the web
session on return and discard stale or unsolicited callbacks.

Use a visible native sheet for each operation. Test whether the browser
session and port survive the handoff. The sheet owns the foreground
radio operation. Distinguish the expected browser pause during launch
from leaving the sheet. Close scanners, advertisements, connections and
the GATT server on completion, cancellation or loss of the active session.

- Start with Android 12 or later. Request Nearby devices access only on
  use. The payer needs `BLUETOOTH_SCAN` and `BLUETOOTH_CONNECT`. The
  receiver needs `BLUETOOTH_ADVERTISE` and `BLUETOOTH_CONNECT` for this
  design. Check hardware support and advertising startup independently.
  Keep older devices on existing routes until their permission model
  has been tested. See [Android Bluetooth permissions](https://developer.android.com/develop/connectivity/bluetooth/bt-permissions).
- Try a 15-second scan with explicit retry. Stop early on selection.
  Keep Bluetooth optional if unavailable, off or denied. Follow Android’s
  [bounded scanning guidance](https://developer.android.com/develop/connectivity/bluetooth/ble/find-ble-devices),
  [BLE roles](https://developer.android.com/develop/connectivity/bluetooth/ble/ble-overview)
  and [advertisement size limits](https://developer.android.com/reference/android/bluetooth/le/BluetoothLeAdvertiser).
- Preserve QR, NFC and address entry without Bluetooth permission. Do
  not require Web Bluetooth, permanent pairing or a new sign-in.
  [Biometric approval](050-web-first-native-capabilities.md) could later
  protect the exact reviewed payment under OakGate policy. It is optional
  future work. An iOS client would need its own device trials.

## What happens without internet?

The phones can exchange a reference over BLE without internet. This
design still needs OakGate to issue and resolve it, authorize payment
and verify the receipt. If connectivity fails before confirmation, stop
and recheck the original request when online. If it fails after
confirmation, recover status before trying again. Never queue an
automatic debit. Offline value transfer, cross-home discovery and
Bluetooth delivery of bearer proofs are outside this proposal.

## First feasibility trials

Start with two phones, a disposable OakGate instance and **no funds**.
Advertise a synthetic reference, resolve it to a test recipient, compare
codes and cancel. Swap phone roles. Then repeat with POS as the advertiser.
Check the actual Android version and peripheral support of each handset
before choosing the test devices.

| Trial | Evidence to collect |
| --- | --- |
| Two tills request identical amounts | People identify the correct merchant and till. Replayed, substituted and expired references cannot authorize payment. |
| Wallet pair and POS pair, each with simulated Cash and Clear | One request per exchange, matching terms on both screens and a verified receiver receipt. A different issuer with the same label fails safely. |
| Two payers confirm together, repeat tap, switch to QR or NFC | One controlled dispatch. External payment races produce a reconciled result or explicit review. |
| Kill either app, interrupt the network, restart the server | No background broadcast, lost receipt, automatic resend or stale approval. |
| Bluetooth off, permission denied, unsupported receiver or ordinary browser | Existing QR, address and NFC paths remain usable. No extra invoice on opening the chooser. |
| Crowded counter | Compare discovery time, time to receipt, wrong selections, retries and fallback rates against QR and NFC. |

Proceed to a small, supervised payment trial only after identity,
receipt arbitration and interruption tests pass. The useful question
for the pilot is whether people can identify the right recipient and
finish payment more easily than with the existing options.
