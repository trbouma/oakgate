# OakGate Android apps

Open this directory as one Android Studio project. The two installable apps
share the Custom Tab host in `shared` and have distinct signing identities.

- [OakGate POS](pos/README.md) handles issuance, verification, payments,
  balance reads and record requests. See the [milestone](../docs/047-android-pos-nfc-milestone.md)
  and [preserved signed APK](releases/pos-0.6/oakgate-pos-0.6.apk).
- OakGate NFC Pilot in `app` is the wallet. The signed 0.3 pilot adds
  native recipient reads for Send and Share to NFC Card. See the
  [physical test record](../docs/049-android-wallet-nfc-milestone.md).

## OakGate NFC Pilot wallet

Use **OakGate NFC Pilot** for the live test on oakgate.safebox.dev. The
separately installed debug app can browse OakGate but cannot activate the
native button. Chrome and NFC are required. Use test accounts and cards.

## Wallet 0.11 · Sweep Credits from a Waveshare POS

Use the matching OakGate service and [POS firmware](https://github.com/trbouma/smartthing#sweep-credits-to-oakgate).
Tap **Sweep Credits** on the terminal, then **Receive → Receive via
Bluetooth → Connect to SmartThing** in the wallet. Check the credit count
and all 16 characters before confirming on the POS and the phone. Return
to the wallet to confirm the amount. This requires physical custody of
the POS. There is no operator login or permanent pairing.

The collection service accepts the original 65-byte Float public key or
a POS key with an extra count byte (1–32). The ticket remains 81 bytes.
For POS, append ASCII S and the count byte to the existing comparison
and authenticated data. The HKDF context is `SmartThing sweep v1`.
Each read carries the total and offset (two unsigned big-endian 16-bit
integers), followed by up to 480 bytes of the encrypted delivery.
The envelope is S, count, sender point, nonce, ciphertext and tag. The
plaintext contains one cashuB receipt per line, separated by LF.

OakGate checks each receipt and redeems all the proofs together. The
phone caches only ciphertext. Retry a pending collection in the same
wallet. The terminal checks proof state directly at Clear Brazil and
cannot see the destination wallet balance. Keep the original ticket
available until the collection finishes.

## Wallet 0.10 · Scan via Bluetooth

Use the signed wallet on Android 12 or later with the matching OakGate
Scan page. On the Waveshare POS, tap **Request 1 credit**. In the wallet
choose **Scan → Scan via Bluetooth**. Grant Nearby devices permission and
compare all eight characters with the display. If they differ, cancel.
**Codes match · Review** reads the request again and opens the usual
payment review. Check the amount, credit and remaining time on the POS
before confirming once. If Bluetooth is unavailable, use the camera
for the same request. Never pay twice after an uncertain result.

The verified wallet channel advertises `oakgate-pos-scan-v1`. The request
ID is single-use and restricted to this operation. A read-only BLE service
`6bb36f70-2d45-464a-b3b7-33291d7bb970` supplies characteristic
`6bb36f70-2d45-464a-b3b7-33291d7bb971`. The first 16 bytes are the
quote ID, followed by the unsigned 32-bit expiry in UTC seconds, big endian.
Version 1 fixes the exact one-credit Clear Brazil NUT-18 profile. The
wallet reconstructs the canonical QR text and shows the first four bytes
of its SHA-256 digest as eight uppercase hex characters. For quote
`00112233445566778899aabbccddeeff` the comparison code is `FCA2F6E5`.
This helps distinguish nearby requests. It does not authenticate the
merchant or establish that the request remains unpaid. Confirm receipt
on the POS. A different request profile needs a new service version.

Check cancellation, permission denial, expiry and disconnect before
approval. Test camera and clipboard fallback, NFC, issuing a Bluetooth
top-up and collecting a Float credit separately. The web button stays
hidden without the native capability.

## Wallet 0.5 and POS 0.9

Both apps use the NFC bottom sheet in `shared/src/main`. On the wallet,
check recipient reads for Send and Share, gift writing, overwrite confirmation,
verification and the funding re-tap. Check Cancel, Back and large text.
Use a disposable card for writes. A successful card match on the phone
still needs server confirmation before the wallet shows a funded gift.

POS 0.9 accepts gift cards for [balance checks](../docs/070-pos-gift-payments.md#check-a-gift-balance)
and payments. Deploy the wallet server and POS service together for balance
support. Both apps keep their existing application IDs and signing keys.

## Wallet 0.4 gift pilot

[Phase 5C.4](../docs/067-android-gift-nfc.md) adds a dedicated inactive
gift writer and read-back activity. The gift capability requires an
enabled server and the signed wallet pilot. It cannot fund or activate
a card. Keep the existing signed 0.3 APK for regression checks.

## Wallet 0.3 pilot

The archived build is [oakgate-wallet-0.3.apk](releases/wallet-0.3/oakgate-wallet-0.3.apk)
with [SHA256SUMS](releases/wallet-0.3/SHA256SUMS). It updates
`dev.safebox.oakgate.pilot.live` in place. Check its signer against the live
wallet association before installation. The 0.2 build predates this protocol.

Both pages load `wallet-nfc.js` before their form scripts. The page requires
a port from `android-app://oakgate.safebox.dev` and the `oakgate-wallet-v3`
reply. Ordinary browsers retain Web NFC. Keycloak sign-in remains separate.
Chrome can report a navigation while opening an intent. The bridge pauses
claims for up to 1.8 seconds, resumes on an aborted or failed handoff and
invalidates pending work on a replacement page. Android enables foreground
reader mode while connecting and requests card removal before returning.

## Build and connect

Build with SDK 35 and JDK 17 or 21. The release variant appends .live to
the application ID. Sign with the dedicated pilot key on the build Mac.
Keep the private key and password out of Git and off the server.

~~~sh
./gradlew testReleaseUnitTest assembleRelease
keydir="$HOME/.android/oakgate-nfc-pilot"
tools="$ANDROID_HOME/build-tools/35.0.0"
cd app/build/outputs/apk/release
"$tools/apksigner" sign --ks "$keydir/pilot.p12" --ks-pass file:"$keydir/store.pass" --out oakgate-nfc-pilot.apk app-release-unsigned.apk
"$tools/apksigner" verify --print-certs oakgate-nfc-pilot.apk
"$ANDROID_HOME/platform-tools/adb" install -r oakgate-nfc-pilot.apk
~~~

For a regular deployment set OAKGATE_ANDROID_PILOT_SHA256 to the
colon-separated SHA-256 signing certificate fingerprint in the operator
environment. Recreate only the app. Verify the HTTPS assetlinks.json
response lists only the intended pilot identity. This grants origin-level
messaging. Never use the debug key. Unset the variable and recreate the
app to withdraw the association. Allow for browser caching.

Without [Digital Asset Links](https://developer.chrome.com/docs/android/post-message-twa)
the site still works and the Android action remains hidden. The device needs
network access to the home and Keycloak. No app-specific login is required.

## Device test

1. Open OakGate NFC Pilot and sign in. Go to Send, choose Automatic, enter an
   amount and select **Read card with Android**. The native button replaces the Web NFC button
   after the handshake. If the Android button is missing, check the app signing
   fingerprint, Chrome, deployed script, home origin and association.
2. Tap a test recipient card. Expect the reader to close and the same amount
   to remain. Review the recipient against the normal Web NFC path. Stop
   before confirming. No card data should appear in URLs, logs or storage.
3. Try an unrelated tag, disabled NFC, Back, timeout, reload and logging out
   in another tab during a read. Verify the card is discarded, a new scan
   is possible and address entry remains usable. Test app switching and
   process death. A lost port requires reopening the app.
4. Open an active share for a disposable test record. Select **Share to NFC
   Card with Android**. Wait for the record recipient prompt, tap and remove
   the card. Check the recipient on the review screen and cancel. Verify
   that no record was delivered. Repeat with Back and an unrelated tag.
5. Run `node --test tests/send*.test.cjs tests/record-card.test.cjs` and the Python Send, card payment,
   Android session and Acorn boundary tests from the repository root.

## Handoff

Chrome validates the origin, then the app requests a channel targeting that
same origin. The Send document retains the transferred port. Its button sends
a random per-read ID over that port and uses a package-specific intent with
only that ID to foreground the reader. The intent alone cannot authorize a
scan. The activity claims the matching in-memory request once. Navigation
invalidates the pending read. The page checks the ID, timeout, payload bounds
and original form session before filling card_payload. Normal server-side
card resolution and payment confirmation remain mandatory.

To disable the pilot remove the Android button and the pilot association.
Browser NFC, authentication and existing payment routes remain independent.

## Collect from a CrowPanel with Wallet 0.9

This pilot needs the matching OakGate service, a signed Android wallet
with the verified origin connection, Android 12 or newer, and a CrowPanel
running Chatterbox with its Float enabled. No POS changes are required.

1. Select **Receive → Receive via Bluetooth**. On a panel offering **Collect 1**, press **EXIT**.
2. Tap **Connect to SmartThing**. Compare all 16 characters. If they match, tap
   **Codes match · Receive** on the phone and press **OK** on the panel.
   Use **EXIT** before approval to cancel.
3. Close the native sheet and wait for OakGate to confirm one Clear Brazil
   Inference Credit. A saved delivery alone is insufficient. If interrupted,
   use the same wallet and **Receive via Bluetooth** again. On the panel,
   **EXIT** checks the receipt or resumes the exact encrypted delivery.

The wallet server creates a P-256 key per collection ticket and stores it
inside the existing encrypted wallet request store. The Android intent carries
only a request UUID. BLE service ending in b960 uses b961 for the panel's
uncompressed public key, b962 for the 16-byte ticket and 65-byte receiver
public key, and b963 for the encrypted response. The match code is the first
eight SHA-256 bytes of the ticket and both public keys in receiver-first order.
Both sides derive a 32-byte AES-GCM key with ECDH and HKDF-SHA256, using the
81-byte ticket and receiver key as salt and `SmartThing float v1` as context.
The authenticated data is the match-code input. The envelope contains the
panel key, 12-byte nonce, encrypted CashuB note and 16-byte tag.

Only the encrypted envelope is cached on the phone. OakGate binds the first
valid envelope to the authenticated wallet before attempting Acorn redemption.
The panel checks the ticket and exact envelope digest over HTTPS. Successful
redemption removes the server's ticket key and ciphertext. Unresolved tickets
remain locked for recovery. Test with one disposable credit before wider use.
