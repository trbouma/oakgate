# 087 — Funded Cards

**Cascade · Possibility · Proposed Android NFC pilot for Clear credits**

**A physical object can possess purchasing power simply by holding a token.**

[Follow a 15-credit purchase](funded-cards.md) · [Existing gift card pilot](gift-cards.md) · [Managed gift lifecycle](062-gift-lifecycle.md)

## What is being given?

**Gifted funds.** The giver hands over spendable Mint Notes. A **Funded Card**
is one way to carry them. It holds a Cashu bearer token directly on a writable
NFC tag. No Acorn, account, signing key or server balance is provisioned for
the card. The same funds could instead be delivered as a token to a wallet.

**A gift wallet with funds.** The giver provisions a separate gift Acorn
and funds it. An **Allocation Card** carries a credential for that wallet.
OakGate can apply the allocation’s rules when the bearer asks to use it.
The giver’s personal wallet remains separate in both designs.

| Decision | Funded Card · gifted funds | Allocation Card · gift wallet with funds |
| --- | --- | --- |
| What does the tap reveal? | Spendable proofs for the whole balance | A credential to request a wallet operation |
| Where does the remainder go? | A replacement token written to the card | It stays in the gift Acorn |
| How does the holder keep it in a personal wallet? | Import and swap the token | Redeem the allocation and transfer the balance under its rules (proposed) |
| Can the giver reclaim it? | No built-in recall, expiry or return for ordinary bearer proofs | A managed wallet can support deadlines and reclamation under [062](062-gift-lifecycle.md) and [075](075-revocable-allocations.md), still proposed |
| What is supported? | Proposed for one Clear Mint Unit at a time | [Cash and Clear payments and incoming transfers tested](074-two-way-allocation-cards.md) |

Choose gifted funds when the giver intends an unconditional handoff. Choose a
managed allocation when a program needs continuing control. A date printed
on a card cannot make a copied bearer token expire. Rewriting a card does
not revoke a credential or invalidate copied proofs. Never migrate existing
cards by guessing the format or silently replacing their contents.

## Prepare the card in OakGate Wallet

1. The giver chooses **Give credits** and selects 100 existing credits of
   one accepted program. Explain that anyone with a usable copy can spend
   them. A gift transfers existing value and grants no treasury authority.
2. Check a blank, writable tag and its usable NDEF capacity. Use a distinct,
   versioned record type and bounded decoding for one unconditional
   `cashuB` token. Keep the display amount informational. Never treat a
   tag UID, printed balance or friendly unit name as proof of value.
3. Use the giver’s Acorn to prepare the exact export once. Protect the
   export and retry state before writing. Read back and compare the complete
   payload before confirming delivery. If interrupted, reconcile the same
   export. A second export risks giving twice. A retained copy remains
   spendable until a successful swap.

The proposed **Give credits** action is separate from creating a managed
gift wallet. Leave current Wallet and POS NFC readers, card pairing, gift
activation, record proofs and payment requests unchanged.

## At the till · 100 in, 15 paid, 85 returned

One online merchant accepts this exact credit at zero fee. The passive
card needs no battery or network connection. The POS needs connectivity,
a writable tag and a trusted path to the merchant’s OakGate service.

| Step | Required evidence |
| --- | --- |
| Quote | Bind one sale ID to the merchant, amount 15, approved mint origin, canonical CMU and full keyset. Display price and expected change. Obtain approval before exchange. |
| Read | Validate the format, proof set, total and credit identity. Check the tag can hold the replacement including NDEF overhead. Decline unsupported, insufficient, mixed or read-only cards before spending. |
| Split | Clear consumes the 100-credit input and returns independent tokens worth 15 and 85. Validate and durably save both before delivering either. |
| Settle | The merchant’s Acorn accepts the 15-credit token through the ordinary wallet-managed receipt path. Confirm credit in Acorn and bind the receipt to this sale exactly once. |
| Return change | Write only the saved 85-credit token to the presented card. Read it back and compare the complete payload. Close the sale only after both settlement and change delivery are confirmed. |

**A split makes change. It does not pay the merchant.** Show **Payment
received · change pending** if the merchant has been credited and the
customer still needs change. Give a final receipt showing the charge and
remainder separately. Never infer a second sale from a recovery tap.

For an exact 15-credit tender, skip splitting and let the merchant’s Acorn
accept the token directly. Once settlement is confirmed, mark the card empty
and verify the write. If that write fails, the old data represents spent
proofs. Never debit again to clear the tag.

## Clear contract

Use the [mint-assisted split API](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-TOKEN-SPLITTING.md)
only when the configured mint advertises `clear_token_split.mode=on` and the
pilot’s zero-fee terms. Never follow a mint URL supplied by an untrusted tag.
For a partial payment, send the saved input and amount to
`POST /v1/token/split` over HTTPS with one private 32-byte random
`Idempotency-Key` encoded as 64 hex characters.

```json
{"token":"cashuB<illustrative-input>","amount":15}
```

Check the returned identity, input total, both token contents, disjoint proof
sets and **100 = 15 + 85**. Reject repeated, conditional or incompatible proofs.
The mint enforces unspent state and signs replacements atomically. No new
credits enter circulation. This proposal excludes sats, offline settlement,
multi-credit purses and automatic top-ups.

## Recover one interrupted purchase

The mint transaction, merchant receipt and NFC write cannot commit together.
Use a durable, encrypted sale journal separate from the card. It is temporary
payment recovery state, never a standing balance for each card.

- **Before submission** reserve the input against competing local sales.
  Save the exact request, independent retry key, sale binding and recovery
  state. Provide the holder a private recovery reference separately from the
  card before risking an irreversible write. A public receipt number or tag
  UID alone must never authorize delivery of change.
- **Split response lost** retry the same body and key within Clear’s current
  24-hour recovery window. The mint can return the original pair even after
  one leg was spent. Never generate a new key or reset a completed leg.
  Quarantine uncertain results after the window for operator reconciliation.
- **Merchant acceptance uncertain** resume the original Acorn receipt and
  verify wallet history. Keep both outputs protected. A failed sale after a
  split requires reconciliation of both legs before any refund.
- **Card removed or write interrupted** resume the recorded sale. Read first.
  If the expected change is already present, verify it without another write.
  If the original token remains, deliver only the saved change after checking
  the holder’s recovery authority and the outstanding obligation. Stop for
  review on a damaged, substituted or conflicting tag, or if change may
  already have been spent. Never restore the spent 100-credit input.
- **Completion** record payment and verified delivery separately, close once,
  and release sensitive recovery material under a defined retention policy.
  Keep tokens, private references, retry keys and NFC payloads out of receipts,
  analytics and logs. User key operations, proof delivery and wallet history
  stay inside Acorn.

## What the pilot must prove

- Measure actual card capacity across denominations. An 85-credit token
  can require more notes and bytes than the original 100. Establish a safe
  upper bound for every supported remainder before accepting a card.
- Test partial and exact sales, insufficient value, wrong CMU, disabled
  splitting, cloned cards racing at two tills, and duplicate taps. Only one
  competing spend may succeed.
- Cut power before and after each durable transition. Test lost replies,
  card removal, a torn write, restart and retry after the recovery deadline.
  Prove one merchant credit and one change obligation per sale. Resolve
  holder verification and lost-card recovery before any funded pilot.
- Test a voluntary import into OakGate. Acorn must complete a blinded swap
  before reporting spendable credit. No gift Acorn is claimed or burned.
  Repeat the existing managed gift and ordinary wallet NFC regression tests.

## Privacy and trust

The till can read the entire bearer balance. An ordinary writable tag cannot
enforce the price, authenticate its holder or stop copying. The first valid
spend wins. Limit the pilot to small amounts and trusted tills. Clear also sees
both outputs of an assisted split and could recognize them later.

A full wallet can keep its next secrets private from Clear by preparing
blinded outputs. This cannot erase past observations, and the holder still
trusts hosted OakGate. Compare [Clear’s privacy model](https://trbouma.github.io/clear/mint-note-privacy/),
[Mainstay’s architectural principle](https://github.com/trbouma/mainstay/blob/main/docs/COMPLEXITY-AND-PRIVACY.md)
and [081 · Direct Bluetooth Payments](081-direct-bluetooth-payments.md).
