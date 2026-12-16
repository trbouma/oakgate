# 071 · Gift cards and the management of bearer wallets

**15 December 2026 · Phase 5C.7 · Deployment checkpoint at `287749e`**

OakGate can now prepare a separate wallet for a recipient who has never
signed in. The Android wallet can write and verify its NFC card. In isolated
trials, the donor funded that wallet and its Acorn paid the merchant’s
original Lightning invoice or Clear request. **Live gift funding and POS
gift payments were both disabled at this checkpoint.**

[Read the visitor overview](gift-cards.md) · [See the project status](project-status.md)

## What changed in the architecture

Previously, pairing a card meant giving it access to an existing wallet.
A gift needs a separate balance, a deadline and a known destination for
any return. The donor’s sign-in authorizes funding. The bearer never
needs the donor’s personal wallet credential.

| Responsibility | Where it lives |
| --- | --- |
| Personal access | [Explicit wallet bindings](055-wallet-resolution.md) associate an authenticated identity with its wallet. A pending [bearer Acorn](057-bearer-storage.md) can exist without that binding. |
| Issuance | The donor’s Android wallet [writes and reads back](067-android-gift-nfc.md) an NFC credential. OakGate checks the issued generation again at activation. POS pairing remains available for existing wallets. |
| Allocation | [Funding approval](069-gift-activation.md) fixes the donor, destination, amounts, issuers, units, fees and term. Activation requires evidence for every funding transfer. The deadline starts at activation. |
| Checkout | The [signed terminal request](070-pos-gift-payments.md) identifies one merchant receipt. OakGate authorizes the payer. Acorn pays the stored code. The merchant’s existing receipt monitor reports success. |
| Accountability | [Settlement records](065-gift-storage.md) retain the funding source, obligations and outcomes. Attribution lets OakGate identify where a return is owed without giving donors a recipient activity feed. |

An NFC card carries a copyable credential. Overwriting the plastic does
not cancel the previous gift, invalidate copies or move funds. When
several drafts used one card, only the credential actually presented
can authorize its matching activation.

## How OakGate handles interruptions

**Funding.** A mixed gift can have several independent transfers. If Cash
arrives and a Clear transfer stalls, the gift stays inactive. The donor
can resume the original approval. OakGate checks each transfer against
its recorded evidence so a confirmed transfer is never submitted again.
The [funding recovery guide](066-gift-funding-recovery.md) covers the
PostgreSQL records, durable Acorn journal and operator procedures.

**Spending.** A receipt admits one card debit attempt across personal and
gift cards. A gift reservation holds the purchase and a bounded fee
allowance. A definitive pre-swap failure releases the hold. Once a swap
may have started, a timeout alone cannot release it. Reconciliation checks
the Lightning payment hash or matches the exact Clear event to the
merchant’s accepted credit and history. It never sends again. Missing
evidence can require manual review.

**Across repositories.** OakGate coordinates authorization and lifecycle
decisions. Safebox Acorn performs wallet operations, recoverable partial
transfers and sweeps, and exposes its journal through a public API.
Clear added recovery support for credit transfers. Separate live Cash
and Clear recovery exercises verified those underlying transfers. The
complete gift checkout was exercised with synthetic funds.

## Where the remaining value belongs

The [lifecycle model](062-gift-lifecycle.md) distinguishes commitment from
redemption. The first confirmed positive purchase records acceptance.
It leaves the original deadline in force for every remaining asset.

| Event | Intended settlement |
| --- | --- |
| First valid redemption recorded before expiry | Lock the personal wallet destination and revoke all copies of the gift credential. Complete each outstanding transfer to that wallet even if settlement finishes later. |
| Deadline passes without redemption | Stop new spending, settle outstanding attempts and return the unspent remainder to the funding wallet, including on partially used gifts. |
| All assets exhausted | Verify that nothing is owed and no balance remains, revoke access and retire the gift once. Preserve settlement evidence. |

These are lifecycle rules. Live redemption, automatic returns and
retirement still need production integration. [Reusing the card after
redemption](059-claim-a-gift-card.md#optional-second-tap) would be a
separate, optional pairing with a fresh credential.

## Evidence at the checkpoint

- **Deployed.** PostgreSQL 17.11 at `0006_timed_gifts`, explicit wallet
  resolution, gift preparation and NFC verification. All ten active
  wallets had bindings. Four verified drafts remained unfunded.
- **Checked after refresh.** The wallet and POS services were healthy.
  POS reported connected with payments available. The public Android
  association matched the preserved POS 0.6 signing certificate.
  Physical NFC regression testing after refresh remained outstanding.
- **Isolated.** Cash, Clear and mixed gifts exercised exact receipt reuse,
  multiple issuers, fee limits, expiry, repeat taps, competing cards and
  a lost response after a mint swap. Android unit tests and the POS debug
  build passed. This checkpoint did not publish a signed POS 0.7 release.

## Next acceptance checks

1. Repeat ordinary wallet, NFC, POS payment, balance and record proof checks.
2. Back up the database and journal consistently. Rehearse the dedicated
   approval, funding and checkout role grants against revision 0006.
   Keep the runtime role unchanged.
3. Verify a signed POS 0.7 installation on the test phone. Validate fee
   limits, journal recovery and a plan for stranded balances before enabling
   the two independent pilot switches.
4. For an approved low-value trial, target 10 sats and 1 Clear credit.
   Check fee feasibility first. Verify both merchant receipts, donor debits,
   gift balances and outstanding holds before expanding the pilot.

[Campaigns and bulk distribution](068-gift-campaigns.md) remain proposals.
A wider rollout depends on demonstrated redemption, returns and closure.
