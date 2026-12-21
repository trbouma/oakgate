# 079 — Finding a payment inbox from an npub

**Cascade · Possibility · Decision deferred · 21 December 2026**

An npub identifies a public key. It contains no relay address. If someone
hands you just their wallet npub, **where do you look for their payment
inbox?**

Keep the current relay prompt while we learn how often people encounter
this problem. This note explores an optional way to make wallets easier
to find across relays. No discovery network has been enabled.

## What worked in milestone 078

In the [live round trip](078-standalone-acorn-payments.md), a standalone
Acorn advertised its inbox on Spurline. OakGate searched Spurline by
default. That shared starting point let OakGate find the recipient with
only an npub. The return trip used an [OakGate payment address](018-safebox-address-discovery.md),
so it did not test discovery from an npub across different relays.

Today, when Acorn generates a new key, it attempts to publish a signed
NIP-17 kind `10050` inbox list on its eligible public home relay. The
owner can opt out. Existing and recovered wallets keep their routing
choices. The home relay stores wallet data, while an inbox relay receives
encrypted transfers. A wallet can use different relays for these jobs.

OakGate checks its local wallets first. For an unknown external npub,
**Send directly to npub** checks the relay entered by the sender or the
instance default if left blank. **Try a relay** lets the sender supply a
hostname. The separate directory lookup option can use a signed profile
as a hint and verify the payment address through the Safebox directory.

If the default search misses, ask the recipient where they published
their inbox list. Without a shared starting point, a relay hint or a
payment address, trying candidate relays can miss a valid announcement.
A miss says nothing about whether the wallet exists. Even the correct
hostname cannot replace a missing signed announcement in the direct flow.

## What stays stable when the route changes?

Mainstay’s [Invariant Identity and Dynamic Resolution](https://github.com/trbouma/mainstay/blob/main/docs/INVARIANT-IDENTITY-AND-DYNAMIC-RESOLUTION.md)
separates the wallet’s identity from the paths used to reach it. A sender
can keep the **npub** in a contact list and resolve the current inbox
when preparing a payment. The recipient can change the inbox by signing
a replacement list with the same key, without moving wallet data or
asking contacts to update the npub.

This proposal concerns where the sender can find that signed list.
A discovery relay can return a copy. The wallet owner signs the routing
choice, and OakGate decides whether it can use the advertised route.

## A possible next step

Suppose a standalone Acorn uses `relay.getsafebox.app` for delivery and
the sender knows only Spurline. The recipient could opt in to publishing
the same signed inbox list on both. The following example assumes OakGate
approves the advertised delivery relay.

| Step | What would happen |
| --- | --- |
| Publish | Acorn signs a list naming `wss://relay.getsafebox.app` as its inbox and copies that announcement to Spurline. |
| Discover | OakGate asks Spurline for the list signed by the recipient’s key. |
| Review | OakGate verifies the signature, checks its delivery policy and shows the destination, amount and fees. |
| Deliver | After confirmation and a fresh check, Acorn sends the encrypted Cash or Clear transfer to `wss://relay.getsafebox.app`. |

Spurline would need only the public announcement for this lookup. The
recipient could change inboxes without changing their npub. A discovery
relay gains no permission to receive payments merely by returning a result.

## What wider discovery would cost

**Privacy.** Each extra copy links a public key to an inbox. A search
also tells each relay which key the sender is looking up. Copies may
persist after a wallet stops advertising. Start with explicit consent for
wider publication and a small, visible list of search destinations. Keep
manual lookup available. Never publish private home addresses, credentials,
balances or payment details as part of discovery.

**Freshness.** A relay can omit an update or replay an older signed list.
Acorn would need to send replacements and withdrawals to previous
publication destinations. OakGate would need to compare verified events
across the queried relays before choosing an eligible inbox. A newer
empty list withdraws the route. An older permitted route must not revive
it. A timeout leaves uncertainty about updates on that relay.

**Payment safety.** Preserve the existing delivery allowlist and checks
for public relay URLs. Bound the number and duration of searches. Require
a new review if the signed event or destination changes before confirmation.
If no trustworthy route remains, stop before spending and offer a retry.
An inbox signature cannot confirm that the recipient accepts a particular
Clear mint and unit, or that the wallet has redeemed a payment.

## When to revisit

The simplest alternative is to share the npub and a relay hint together,
for example in a QR code. That avoids extra public copies and works when
the recipient can share both details. Wider discovery helps most when
the sender already has an npub and cannot easily ask for a relay.

If repeated lookup failures justify a pilot, first test two independent
relays with disposable wallets and no funds. Compare the current prompt,
a shared hint and opt-in publication. Record lookup success, delay and
the number of relays contacted without retaining public keys. Exercise
inbox changes, withdrawals, stale copies, invalid signatures, unavailable
relays and disallowed destinations before testing payments.

Leave three decisions open for that pilot. Who chooses the discovery
relays? When should a partial lookup block payment? Does the improvement
over sharing a hint justify exposing the key to more relays?
