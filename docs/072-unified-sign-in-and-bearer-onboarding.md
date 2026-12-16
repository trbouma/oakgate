# 072 · Unified sign-in, card recognition and bearer onboarding

**16 December 2026 · Design proposal · Deferred until after the NFC payment pilot**

## First, issue a card and spend from it

The next milestone is a physical test of the existing [gift card workflow](071-gift-card-milestone.md).
A donor should be able to write and verify a card in the Android wallet,
[fund and activate it](069-gift-activation.md), then hand it to someone who
can make [Cash and Clear purchases at the POS](070-pos-gift-payments.md)
without registering. Verify the donor debit, remaining gift balances,
merchant receipts and any outstanding reservations. Repeat the ordinary
wallet and NFC regression checks.

**Nothing in this proposal is a prerequisite for that test.** Keep the
checkout, issuance, authentication and deployment settings unchanged by
this design. A POS payment, balance inquiry, proof request or pairing tap
must never start sign-in or redemption.

## One welcome screen

A person arriving with a card may have no idea which kind it is. Offer
one **Tap a card** action in the wallet and explain the next step after
the read. Only start reading when the user asks.

| Proposed action | What the person can do |
| --- | --- |
| **Sign in with a passkey** | Approve on a supported device, for example with a fingerprint. |
| **Tap a card** | Use an enrolled personal card to sign in or explore choices for a gift. |
| **Google or email** | Use the existing Keycloak sign-in. |
| **Create an account** | Register through the existing account setup flow. |

Keep the hosted pages shared between Android and the browser. Discover
each operation through the verified, versioned native bridge. An app that
can read a payment recipient may lack the welcome-screen reader. Preserve
the existing Web NFC sign-in where supported. If gift reading is unavailable,
explain how to continue on a compatible Android wallet. Keep ordinary
sign-in available if the bridge is absent, times out or disconnects.

### Sign in with a passkey

Follow [045](045-keycloak-passkey-sign-in.md). Enroll from an authenticated
account by choice. Keycloak verifies the passkey and OakGate resolves the
same issuer and subject to the same wallet. The device chooses the available
verification method, which may include fingerprint, face or screen lock.
Keep biometric data on the device. A local unlock cannot create a server
session or approve a payment. See [050](050-web-first-native-capabilities.md).

### Recognize the card

The reader can use the NFC record format to select a candidate flow.
Only server verification can establish what the credential permits.

| Card presented | Proposed response |
| --- | --- |
| Personal card (`OGC2`) | Continue through the existing dedicated Keycloak card flow. Require enrollment and the applicable PIN policy. |
| Gift card (`OGG1`) | Offer gift onboarding. Possession conveys no personal identity or access to the giver’s account. |
| Unknown, unsupported or unavailable credential | Give a brief retry or alternate sign-in option. Disclose no account details. Never offer to overwrite the card here. |

For personal cards, preserve [027](027-keycloak-nfc-login.md). An ordinary
payment card has no sign-in rights unless explicitly enrolled. The dedicated
Keycloak flow still checks the one-use challenge, card status, wallet
binding and enabled account. The current native channel belongs to the
OakGate origin. A future native sign-in handoff must respect the separate
Keycloak origin. Until that handoff is designed and verified, use a fresh
read on the existing Keycloak page. Never pass a raw card through a URL,
redirect, launch intent or log.

## When someone taps a gift

> **Gift card recognized**
>
> You can keep using the card until it expires. To keep the remaining
> balance beyond that date, move it into your own wallet. Signing up
> alone won’t move the funds.
>
> **Sign in to an existing account** · **Create an account** · **Keep using the card**

Recognition is only a hint about the format. Show no balance, donor identity
or confirmation of available funds at this point. Choosing to keep using
the card dismisses the prompt. Nothing has been reserved, rewritten or
transferred. The original deadline still applies.

1. **Choose the destination.** Sign in to an existing account or register
   and complete personal wallet setup. If already signed in, offer to use
   the current wallet or switch accounts. Resume pending setup. Stop on a
   conflicting binding. Never infer ownership from an email match.
2. **Tap again.** After authentication, request a deliberate new read.
   Bind a short-lived, single-use challenge to the session, destination,
   gift and credential generation. Validate the card and deadline on the
   server. Treat the first scan as navigation only.
3. **Review and confirm.** Show the destination, expiry, remaining Cash
   and each Clear mint and unit, fees and expected net receipts. Explain
   that every copy will stop working once the claim is accepted. Require
   fresh authentication and explicit consent. Refresh the review if terms
   change. Cancelling before acceptance leaves the gift unchanged.
4. **Settle once.** Follow [059](059-claim-a-gift-card.md). The first valid
   claim committed before expiry wins, even when cards have been copied.
   Serialize it with purchases, expiry and other claims. Wait for uncertain
   debits. Lock the destination and revoke all gift copies atomically.
   Resume interrupted transfers under their original operation identifiers.
5. **Show the receipt.** Keep the status at **Redeeming** until every asset
   arrives. A delay past expiry cannot redirect a locked claim. Transfer
   only the remaining value. The recipient keeps their own wallet identity
   and history. Verify settlement and emptiness before [retiring the gift](062-gift-lifecycle.md).

An unfunded, expired, exhausted, revoked or previously claimed gift cannot
start a new redemption. An authenticated winner can resume a pending claim
from its operation reference. A copied card alone cannot resume it.

## Optional reuse of the wristband or card

After successful redemption offer **Use this card with my wallet** or
**Done**. Verify the recipient and the matching retired credential, ask
before overwriting, write a fresh personal credential and verify it before
activation. A skipped or failed rewrite leaves the redeemed funds intact.
Enabling sign-in with that personal card requires separate enrollment.

## Later implementation checks

- Test passkey enrollment, cancellation, device loss and fallback against
  the same account. Confirm that ordinary sign-in still opens the same wallet.
- Test the welcome screen in a browser, an older app and a compatible app.
  Exercise missing NFC, a disconnected bridge, an unenrolled card and a
  revoked sign-in credential.
- Exercise existing, new and pending accounts. Race two copies of a gift
  against checkout and expiry. Recover a partial transfer after restart.
- Verify that the donor receives no recipient details and that a previous
  copy cannot access a personal wallet after reuse.
