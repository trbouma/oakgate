# OakGate POS for Android

The POS module is a separate app from OakGate NFC Pilot. The two APKs share
the Chrome Custom Tab host in `android/shared`. POS targets only
https://pos.oakgate.safebox.dev and retains the existing Chrome terminal
activation, device key, session and signed POS operations. No wallet PIN or
account token is passed to Android. The app needs an NFC phone with Android
8 or later, Chrome and a writable NDEF-formatted card such as an NTAG215.

## POS 0.8 native NFC sheet

Payment, balance, record presentation, writing and verification use one
foreground reader over the dimmed POS page. Cancel or use Back to leave
the reader. Tapping the background does nothing. The sheet closes after
card removal and the POS page reports the result.

On a phone, first open a payment and cancel before tapping. Check that the
amount stays on screen and that the reader can open again. Check all five
actions in portrait and landscape with large text. The amount or record
category must be readable, and the controls reachable by scrolling.
Confirm that writing still requires **Write card** and a separate read-back.
Use a disposable card and a test sale for these checks.

## Preserved pilot build

The [signed APK](../releases/pos-0.6/oakgate-pos-0.6.apk) is the installation
artifact for the [14 December milestone](../../docs/047-android-pos-nfc-milestone.md).
Check it before installing. From the repository root with one test phone attached,

~~~sh
cd android/releases/pos-0.6
shasum -a 256 -c SHA256SUMS
"$ANDROID_HOME/build-tools/35.0.0/apksigner" verify --verbose --print-certs oakgate-pos-0.6.apk
"$ANDROID_HOME/platform-tools/adb" install -r oakgate-pos-0.6.apk
~~~

Confirm the certificate matches the milestone before running the install step.
Keep this file unchanged when building a new version.

## Issue a test card

1. Open **OakGate POS**. If prompted, activate it with a POS terminal key
   created in the wallet's Preferences. Keep that key private.
2. Choose **Pair NFC Card**. Approve using the wallet link on this phone or
   scan the QR from another device. Match the terminal and pairing code,
   save the PIN privately and acknowledge it. Return to POS and check status.
3. Check the wallet label and choose **Prepare card for this wallet**.
   Use only a disposable test card. Replacing the contents erases existing
   NDEF data and does not revoke any previously issued credential.
4. Check the overwrite box, select **Write with Android**, then confirm
   **Write card** on the native screen. Hold the card steady until prompted to remove it.
5. Remove the card, choose **Read back and verify with Android**, and tap
   again. Only the server's issued result confirms activation. If interrupted,
   try read-back before attempting another write. A different card must fail.
6. Revoke unused test cards through **Preferences → Your NFC cards**.

Plain **Write card** on the POS web page indicates Web NFC fallback. Check
the certificate, Chrome and the deployment if native labels are absent.

## Native payment, balance and proof reads

Version 0.6 advertises native reads after the POS page completes its verified
handshake. Older apps and ordinary browsers keep the Web NFC controls.
The browser pairs each read with one action and a fresh ID. It accepts a
result only once, on the visible original page, within 30 seconds.

- **Pay with Android NFC** shows the receipt amount. A tap initiates payment
  without a PIN. Use a test receipt and card only when you intend to pay.
- **Available Balance · Android NFC** reads a card. Select **Show available
  balance** to request the balances. POS 0.9 also supports verified gift
  cards when gift checkout is enabled. Check the deadline and each asset.
  An inactive gift should show its status without an available amount.
- **Request with Android NFC** shows the requested record category.
  **Show Record** remains a separate action.

The browser sends each result through the existing signed POS operation.
The card travels only on the message port and the existing HTTPS request.
Never log the read result. Test with synthetic data using
`node --test tests/pos-native-reads.test.cjs` from the repository root.

## Troubleshooting the Chrome connection

Use POS 0.6 or later for all five workflows. A successful POS launch produces
a single "Message channel ready" per navigation in the OakGateTab Android
log, followed by "POS page connected to native NFC" from OakGatePOS.
Origin verification alone does not establish this connection. Requesting
a channel triggers a second origin callback. Never request another channel
from that callback for the same page. If Android reports that Chrome
exceeded the service connection limit, save any unfinished browser work,
restart Chrome and reopen POS. Keep the browser data and terminal key intact.

## Release

From android/ with JDK 21 and Android SDK 35, build and sign locally.

~~~sh
./gradlew :pos:assembleRelease :pos:testReleaseUnitTest :pos:lintRelease
tools="$ANDROID_HOME/build-tools/35.0.0"
keys="$HOME/.android/oakgate-pos-pilot"
cd pos/build/outputs/apk/release
"$tools/apksigner" sign --ks "$keys/pos.p12" --ks-pass file:"$keys/store.pass" --out oakgate-pos.apk pos-release-unsigned.apk
"$tools/apksigner" verify --print-certs oakgate-pos.apk
"$ANDROID_HOME/platform-tools/adb" install -r oakgate-pos.apk
~~~

Set OAKGATE_POS_ANDROID_SHA256 on the POS service to the colon-separated
SHA-256 certificate fingerprint of the dedicated POS signing key. Recreate
only POS. Check /.well-known/assetlinks.json on the POS origin for
dev.safebox.oakgate.pos and the correct certificate. This grants origin-level
messaging permission. Never publish a debug certificate. To withdraw the
association unset the variable, recreate POS and allow for browser caching.
The initial pilot override is separate from the normal deployment. Include
these changes and the fingerprint before a routine POS rebuild.
