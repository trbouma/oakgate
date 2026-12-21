# Using OakGate with or without an app

**You can use OakGate in a web browser.** Open your provider's OakGate
website and sign in. If you often tap cards, the Android wallet pilot adds
a reader to the same familiar screens. You keep the same account and wallet.

## How would I pay someone?

Imagine a friend hands you their OakGate card. On the Android wallet,
choose **Send → Automatic → Read card with Android**. Hold the card near
your phone when prompted, then remove it. Check the recipient and amount
before you confirm. Reading the recipient's card in Send leaves the payment
for you to approve.

At a laptop, ask your friend for their payment address and enter it in
**Send**. You can review the payment there too. You don't need to install
the app or pair a card to use an address.

If your friend runs a standalone Acorn, ask for their wallet’s public key
(npub). [See how to pay by npub and receive a payment back](standalone-acorn-payments.md).

## Which option should I use?

| I want to… | Where to start |
| --- | --- |
| Check my balance or receipts | Open OakGate in a browser or the Android wallet. |
| Read a recipient's card | Use **OakGate NFC Pilot** on a compatible Android phone. Some browsers can also read NFC cards. |
| Share a record | Use the sharing QR code in the browser, or tap the recipient's card in the Android wallet and review the destination. |
| Issue a card at a checkout | Use the separate **OakGate POS** app with an activated terminal and compatible hardware. |

The Android pilots connect to the live hosted services. You need a network
connection. If you run a checkout, be aware that tapping a card for a
pending POS payment can debit it.

[Find the Android apps](releases.md){ .md-button .md-button--primary }

## Could I use my fingerprint or face?

That's a proposal for later. The idea is to let you use your device's
screen lock to sign in with a passkey where supported. A separate prompt
could ask you to approve a particular payment or record share after
reviewing the details. Your fingerprint or face data would stay on the
device. Your provider would still look after your hosted wallet keys.

Switching to a browser should give you another way to complete the same
checks. If a payment requires extra approval, opening it on a laptop
should still require equally strong approval.

## What if I lose my phone?

If you have another sign-in method available, open your provider's OakGate
website on a trusted device and use it to access the same account. If you
cannot sign in, contact your provider about available recovery options.
Installing the app again cannot establish your identity.

The proposed design calls for testing replacement and revocation before
a phone is required for any sensitive action. Recovering access to your
hosted account is different from [taking independent control of a wallet](004-go-independent.md).

[Read the architecture decision and roadmap](050-web-first-native-capabilities.md)
