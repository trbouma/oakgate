# 050 — Web-first architecture and native capabilities

**14 December 2026 · Architecture decision and roadmap**

[Visitor overview](using-oakgate.md) · [Android wallet evidence](049-android-wallet-nfc-milestone.md) · [Android POS evidence](047-android-pos-nfc-milestone.md)

## Decision

Keep essential wallet tasks available through a browser. Add a device feature
when it improves a specific task, and define a usable alternative before
making the feature part of a workflow. OakGate applies the same authorization
policy to every route to the same operation.

The Android pilots already use this pattern for NFC. Passkeys, biometric
approval, device management and an iOS client below are proposed work.
This decision changes no running service, authentication policy or app.

[Nearby payments over Bluetooth Low Energy](077-bluetooth-payments.md)
explores how the same bridge could let a payer discover a wallet or POS
request while preserving browser checkout and explicit payment approval.

## Where the responsibilities sit

| Question | Responsible party | Boundary |
| --- | --- | --- |
| Who signed in? | Keycloak authenticates. OakGate validates the sign-in and maintains the session. | The issuer and subject identify the account. A matching email cannot link a wallet. |
| What may happen now? | OakGate checks permissions, the reviewed action and any required proof of approval. | A valid session alone cannot satisfy a requirement for fresh approval. |
| Who can operate the wallet keys? | The provider retains custody. OakGate calls Acorn through its central wallet adapter. | A device credential can approve a request. It cannot become an Acorn key or change custody. |

Acorn performs all operations involving a user's wallet private key. Nostr
protocol and relay operations use Stroma, through Acorn for user-key operations.
Keep device approval keys separate from both wallet keys and the operator's
service identity. The provider retains the ability to operate the hosted wallet.
A biometric prompt cannot remove that trust assumption.

See [session authentication and custody](044-session-authentication-and-wallet-custody.md)
and [Mainstay principles](010-mainstay-principles.md).

## What the Android pilots demonstrate

The wallet opens the hosted interface in a Chrome Custom Tab. Chrome handles
the existing sign-in and session. After origin verification, the app and page
establish a private message channel and agree on a protocol version. The page
offers a native action only when that connection is ready. The launch intent
carries a request ID. The card result travels over the channel.

In **Send**, tapping a recipient card supplies input for review. A person on
a laptop can enter the payment address instead. In **Records**, the recipient
card selects a destination. A QR code offers another way to share. In either
case the server still checks the request. A recipient card does not sign in
the wallet holder or authorize a debit.

The POS app has a separate origin, signing identity and terminal permissions.
Writing a physical card requires compatible hardware. A POS payment tap can
initiate a debit under the terminal's existing rules. The wallet's recipient
review model does not describe that flow.

See the [original mobile proposal](046-mobile-api-design.md) and
[component release process](048-release-process.md). A hosted change can
affect installed apps. Test current and older clients, missing capabilities
and ordinary browsers when changing the bridge.

## Proposed sign-in and approval flows

### Sign in to the same account

Follow the [Keycloak passkey proposal](045-keycloak-passkey-sign-in.md).
Offer passkeys through Keycloak in the browser and the app's hosted sign-in.
The device may offer a fingerprint, face check or screen lock depending on its
capabilities and policy. Keep biometric data on the device. OakGate should
receive the normal validated sign-in result. Never infer a particular
biometric method from a successful sign-in.

A local app lock may help with privacy on a shared device. It cannot protect
a session opened separately in the browser. Enforce sensitive actions on
the server even when the app reports that it is unlocked.

### Approve one specific action

Consider a payment for 25 units to a named recipient. If the amount changes
to 250 after review, the earlier approval must fail on every client.

1. OakGate prepares a short-lived, single-use challenge tied to the account,
   session, operation, recipient, amount and unit, and applicable fees. For a
   record, bind the exact record version, recipient and scope of disclosure.
2. Display those details before requesting approval. A proposed native path
   would use a registered device key gated by local verification. A browser
   path could use a WebAuthn assertion tied to this request. Define the
   verifier and credential scope explicitly. A Keycloak login assertion
   cannot be reused as a transaction signature.
3. OakGate or its designated verifier checks the proof against the registered
   credential, expected origin or app binding, required verification level
   and outstanding challenge. Reject a client-supplied success flag. Retain
   session, permission and CSRF checks.
4. Recheck the reviewed details and credential status. Consume the approval
   atomically with recording the operation. Use the existing durable payment
   workflow so a retry cannot spend twice. Resolve uncertain outcomes from
   authoritative state before inviting another attempt.

The bridge can advertise available features. It has no authority to lower
the required assurance. Cancellation, lost connection, expiry, account change
or edited details invalidate pending approval. Offer a new attempt through
an equivalent enrolled method. If none qualifies, stop the operation and
explain the recovery options. Do not silently fall back to a weaker method.

Keep [recovery disclosure](016-recovery-disclosure.md) under its existing
fresh same-account authentication and one-use disclosure rules. Any future
change to those rules requires a separate review.

## Device loss and replacement

Before enabling a device-dependent requirement, verify that the user can
use an independent alternative. A second method available only on the same
lost phone cannot serve that purpose.

- **Enroll** after fresh authentication of the same account. Record which
  authority manages each credential and provide a recognizable label.
- **Replace** through an enrolled alternative or a separately verified
  recovery process. Preserve the issuer and subject mapping. If identity
  cannot be established, block enrollment and explain where to get help.
- **Revoke** lost-device sessions, pending approvals and device credentials.
  Manage passkeys at the issuing authority. Explain the effect of revoking a
  credential shared across devices. Verify that the old device can no longer
  approve actions before considering replacement complete.

Regaining access to a managed account is separate from independently
restoring an Acorn. [Go Independent](004-go-independent.md) remains planned.

## Delivery sequence and acceptance criteria

| Stage | Evidence required before proceeding |
| --- | --- |
| 1 · Browser baseline | Complete Send by address and record sharing by QR with the bridge unavailable. Test unsupported devices, cancelled reads, stale responses and old app versions. |
| 2 · Optional sign-in | Pilot passkey enrollment, cancellation and sign-in through Keycloak. Verify the same wallet opens in a browser and Android. Demonstrate an independent sign-in method on another device. |
| 3 · Loss rehearsal | Simulate loss of the only phone. Recover the same account, revoke prior access, enroll a replacement and reject old sessions and pending approvals. |
| 4 · Sensitive actions | Use synthetic payments and records. Reject changed details, wrong accounts, revoked credentials, replay, expiry and weaker browser routes. Show that retries produce at most one operation. |
| 5 · Other platforms | Evaluate iOS against the same user tasks and server checks. Validate its own trusted handoff and browser fallback before promising feature parity. |

Keep optional features disabled for users who cannot meet the corresponding
recovery and verification requirements. Decide which actions warrant added
approval, what evidence qualifies, and who handles loss of every credential
before a production rollout.

## Related proposal

[Bearer Acorns](051-bearer-acorns.md) explores how a recipient could spend
with a funded card before linking a sign-in to the same wallet.
