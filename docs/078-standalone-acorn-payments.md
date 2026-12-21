# 078 · Payments between OakGate and a standalone Acorn

**21 December 2026 · Live pilot · [OakGate d353ff9](https://github.com/trbouma/oakgate/commit/d353ff9f5cf7fd960ec284969bf2164d285df31a) · [Safebox-Acorn f475293](https://github.com/trbouma/safebox-acorn/commit/f4752931bb0d53a68cb789dac6f6cee88783074a)**

A newly created standalone Acorn received Cash and Clear Brazil credits
from OakGate, then sent some of each back. The standalone wallet had its
own keys and no OakGate account, registered handle or NIP-05 address.
The two directions used different ways to find the recipient.

[Visitor overview](standalone-acorn-payments.md) · [Project status](project-status.md) · [Address discovery](018-safebox-address-discovery.md)

## The live round trip

The standalone wallet started empty. All balances below are from that
wallet’s perspective. One sat is the smallest unit of bitcoin.

| Step | Cash | Clear Brazil |
| --- | ---: | ---: |
| Encrypted transfers found in the inbox | 4 sats | 3 credits |
| Credited after acceptance | 3 sats | 3 credits |
| Net payment requested back to OakGate | 1 sat | 1 credit |
| Total debited for the return, including fees | 3 sats | 1 credit |
| Final standalone balance | **0 sats** | **2 credits** |

The incoming Cash transfer carried 4 sats. Acorn recorded a 1-sat
acceptance fee and the mint confirmed 3 sats unspent. To deliver 1 sat
back, Acorn quoted 1 sat for the sender’s mint operation and included
1 extra sat in the transfer to cover the recipient’s fee. The resulting
3-sat debit exhausted the Cash balance. These were the fees observed
in this test. The initial OakGate sender’s total debit was not measured.

Clear Brazil used mint `https://brazil-mint.safebox.dev` and unit
`cmu-0021d2d6267eec95`. Acorn recorded acceptance of 3 credits into
spendable state with no pending Clear receipt. Sending 1 back left 2.
No Clear fee was observed.

## Wallet identity and the delivery path

The pilot illustrates Mainstay’s [Invariant Identity and Dynamic Resolution](https://github.com/trbouma/mainstay/blob/main/docs/INVARIANT-IDENTITY-AND-DYNAMIC-RESOLUTION.md).
The Acorn’s **npub** identified the wallet. Its signed inbox list told
OakGate where to deliver the payment. OakGate verified the signature
against that key and checked the advertised relay against its own policy.

Spurline served three roles in this test. It stored encrypted wallet data
as the home relay, answered the lookup and received encrypted payments
as the inbox relay. The pilot demonstrated signed route discovery on one
relay. It did not test moving the wallet or changing its inbox.

## OakGate to Acorn · discovery by public key

1. The Acorn CLI generated a fresh wallet using `wss://spurline.safebox.dev`
   as its home relay. Initialization automatically published a signed
   NIP-17 kind `10050` inbox list. No manual publication was needed.
2. The deployed OakGate lookup independently verified the author, signature
   and approved relay. Spurline was both the default search relay and the
   advertised delivery relay in this test.
3. The sender used **Send directly to npub**. OakGate checks the signed
   announcement again before sending. Acorn delivers encrypted NIP-59
   envelopes, with inner kind `7378` for Cash and `7379` for Clear.
4. The receiving CLI previewed each transfer against the new wallet key.
   Explicit acceptance and fresh balance reads established the credited
   amounts. Inbox delivery alone did not establish spendability.

## Acorn to OakGate · discovery by payment address

Acorn resolved the recipient’s OakGate payment address through the
[Safebox directory](018-safebox-address-discovery.md). The directory
advertised the wallet key, Spurline and support for both payment types.
Acorn sent the payments using that key and relay. Both signed outer
events were read back from Spurline and matched the intended recipient.
The operator confirmed receipt in the OakGate app. The return amounts
above are the requested net amounts, with no separate audit of the
recipient’s ledger.

## What to check before repeating the test

- Use a dedicated test wallet. With a public home relay, run
  `acorn inbox-relays` to check its announcement. Automatic publication
  applies to newly generated Acorn keys. Imports, recovery and OakGate’s
  supplied-phrase provisioning do not automatically rewrite inbox lists.
- Verify the full wallet npub with the recipient and confirm support for
  the exact mint and unit. A signed list authenticates a relay choice.
  It cannot establish identity, wallet compatibility or future redemption.
  OakGate still requires an approved delivery relay.
- Preview with `acorn receive-ecash --preview` and
  `acorn receive-clear --preview`. Match the intended transfers before
  accepting. Clear receipt storage and final acceptance are separate steps.
  Check `acorn balance --verify`, `acorn clear balances` and both histories.
- Keep payment addresses, public keys and event IDs out of published test
  reports to avoid linking the participants. Never share recovery material.

This exercise covered one live relay and one Clear issuer. It did not test
two-way discovery by npub, arbitrary Nostr clients or Lightning routing.

[Proposal 079](079-npub-inbox-discovery.md) explores how a sender could
find the inbox when the two wallets start on different relays.
