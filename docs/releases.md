# OakGate releases and downloads

Choose **Wallet** to send a payment or share a record. Choose **POS** to
run a checkout or issue a card. The apps have separate version numbers
and can be installed together.

[Android Wallet v0.3](https://github.com/trbouma/oakgate/releases/tag/oakgate-wallet-android-v0.3){ .md-button .md-button--primary }
[Open the Android POS v0.6 release](https://github.com/trbouma/oakgate/releases/tag/oakgate-pos-android-v0.6){ .md-button .md-button--primary }
[Browse all releases](https://github.com/trbouma/oakgate/releases){ .md-button }

## Wallet · OakGate NFC Pilot

On an NFC phone with Android 8 or later and Chrome, open the wallet v0.3
release. Under **Assets**, download **oakgate-wallet-0.3.apk** and install it.
If you allow Chrome to install apps, turn that permission off afterward.
Enable NFC and open **OakGate NFC Pilot**. Sign in as usual.

- For payments, choose **Send → Automatic → Read card with Android**.
- For records, open an active share and choose **Share to NFC Card with Android**.

Wait for the reader prompt, tap and remove the card, then review the recipient.
The app connects to the live wallet. Cancel at review when testing.
See the [wallet test record and verification steps](049-android-wallet-nfc-milestone.md).

## POS · OakGate POS

On an NFC phone with Android 8 or later and Chrome, open the **v0.6** release.
Under **Assets**, choose **oakgate-pos-0.6.apk**. This is the signed app.
The source code archives are for developers. The small **SHA256SUMS** file
lets you [check the download](048-release-process.md#verify-a-download).

Open the APK to install it. If Android asks for permission to install from
Chrome, turn that permission off again after installation. Enable NFC,
open **OakGate POS** and activate the terminal if prompted. Look for
**Android NFC** before tapping a card.

!!! warning "The pilot connects to a live service"
    Start with **Available Balance** on a test card. A tap during a pending
    payment can debit funds without a PIN. Issuing a card overwrites its
    existing data.

## What does v0.6 tell me?

A **commit** captures the project files at a point in development. The
**main** branch advances as people make changes. A **tag** gives one commit
a lasting name. For example, [oakgate-pos-android-v0.6](https://github.com/trbouma/oakgate/tree/oakgate-pos-android-v0.6)
marks [commit 0079707](https://github.com/trbouma/oakgate/commit/0079707009e163f31b65e8f5cfa2b4e7c08797ed).
The tag covers the whole repository. Its name tells you which part was released.

A **GitHub release** pairs that tag with notes and downloadable files.
You can return to the same release to install the same build on a second
phone, even after development has moved on. For an update, check the
component and platform in the title before choosing a version.

## What was tested on POS?

The pilot team wrote and verified a card on v0.5. On v0.6 the operator
confirmed balance checks, record presentation and payment. The v0.6 app
includes all five operations. The [physical test record](047-android-pos-nfc-milestone.md)
explains which checks ran on each build.

The APK handles NFC on the phone. Chrome opens the terminal interface at
`pos.oakgate.safebox.dev`. That service can change independently. Installing
an older APK leaves the current service in place, so check the release notes
for compatibility before relying on a previous version.

[Project status](project-status.md) · [How maintainers publish a release](048-release-process.md)
