# 080 — SmartThing Bluetooth refills

Android wallet 0.7 adds a delivery option to **Send payment → Issue token**.
The [nearby checkout proposal](077-bluetooth-payments.md) discovers requests.
This separate pilot delivers a bearer token the holder has already withdrawn.
It never issues a second token and introduces no server payment endpoint.

## Try a small refill

Use Android 12 or newer with Bluetooth enabled, the signed OakGate wallet and
a provisioned standalone SmartThing. Start with one or two Clear Brazil
Inference Credits. Ordinary browsers and older wallets retain QR and copy.

1. Issue a token for 1–100 Inference Credits. Keep the issued token page open.
2. Tap **Top up** and **Receive via Bluetooth** on SmartThing, then **Send via Bluetooth** in OakGate.
   Grant Nearby devices access. Only one SmartThing should be receiving nearby.
3. Compare all 16 characters on both screens before sending. Cancel on any
   mismatch. Check the amount and eight-character receipt on both screens
   before accepting on SmartThing.
4. Wait for the board to save and restart. Verify its combined credit count.
   Removing OakGate's encrypted copy after delivery helps prevent double use.
   Never use the QR or clipboard copy to spend a delivered token.

If interrupted, check the board before trying again. A missing acknowledgement
is ambiguous. Cancelling does not refund issuance. The board checks the token
format, mint, unit, keyset and amount. Only the mint can determine whether the
proofs are spendable. Use freshly issued tokens from your own wallet.

## Reconnect the Android wallet

Chrome can keep a wallet page open after Android stops the wallet process.
On an eligible issued-token page, the QR code remains usable while the
Bluetooth action waits for the verified app. Wallet 0.8 adds **Reconnect
OakGate Wallet**. Install the updated wallet and deploy the matching pages
before testing. If the token is already visible, keep that tab open.

The visible page probes its private message port every ten seconds while
idle and checks again when returning to the foreground. An unanswered
probe expires after four seconds. An Android token page with no initial
connection offers reconnection after five seconds. Probes contain no
payment data. They never request another Chrome channel. In-flight actions
keep their own deadlines and receipt handling.

Reconnect opens a new Custom Tab. Android maps a restricted route to a GET
on the fixed OakGate origin. For Bluetooth this includes only the existing
payment reference. The server checks the signed-in wallet owner before
rendering the saved token. The intent carries no Cashu token, QR contents,
form data or card payload. No issuance or delivery runs automatically.
If delivery was uncertain, check SmartThing before sending anything again.

Send, record sharing and gift cards also use the connection check. Reopening
a page will not copy unsaved form entries, restart a read or write, extend
a record share, or submit a payment. Browser NFC remains available where
supported. The POS app has no reconnect route.

For a dry run, open Send in Wallet 0.8, confirm the Android reader appears,
and simulate loss of the wallet process with the Chrome tab still open.
Check that the reconnect action restores the Android reader in a new tab
without launching a scan. Test a previously issued, undelivered token only
after confirming the board balance and verifying that the original token
has not been spent.

## Transport and recovery

The verified Custom Tab sends the token in memory. An Android intent carries
only a single-use request ID. Scanning starts on demand. The ESP32 advertises
for one two-minute window with Wi-Fi payments paused. It presents the first
eight bytes of SHA-256 of its fresh uncompressed P-256 public key as hex.
The person comparing the screens authenticates the receiver. Skipping that
check could deliver the token to another device.

The sender uses ephemeral P-256 ECDH and HKDF-SHA256 with receiver public key
as salt and ASCII `SmartThing refill v1` as info. A 32-byte key protects the
payload with AES-GCM. An initial two-byte big-endian length precedes the
sender public key (65 bytes, also authenticated as AAD), 12-byte IV,
ciphertext and 16-byte tag. Plaintext is a random 16-byte receipt, one-byte
amount and ASCII cashuB token. GATT writes use acknowledged 20-byte chunks.
The receipt comparison uses the first four bytes of SHA-256 of the receipt.
The phone requires the full random receipt after durable storage.

An idle board can hold one additional token. SmartThing promotes it in the
checkpoint that settles the active token's last credit. A pending payment,
full reserve or missing standalone session prevents a refill. The board
remembers the latest refill hash only. This pilot cannot revoke other bearer
copies or guarantee exactly-once delivery. The physical comparison and
interruption checks are part of the pilot acceptance test.
