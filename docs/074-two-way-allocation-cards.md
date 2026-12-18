# 074 · Two-way NFC payments on an Allocation Card

**18 December 2026 · Live pilot · OakGate `153f732` · Wallet 0.6 · POS 0.9**

The same physical gift card received value from an Android wallet and
paid a merchant at an Android point of sale. The operator confirmed both
directions for **Cash and ImagineIF Clear credits**. The person carrying
the card needed neither a phone nor an OakGate account.

[Visitor overview](two-way-payments.md) · [Allocation Card design](073-allocation-cards.md) · [Project status](project-status.md)

## What the pilot demonstrated

At [milestone 071](071-gift-card-milestone.md), funding and checkout had
passed isolated trials. This checkpoint records live use on one OakGate
server. Issuance and the first sales preceded the Wallet 0.6 update,
which added incoming NFC payments.

| Step | Cash | ImagineIF credits |
| --- | --- | --- |
| Issue, verify and fund the gift | 100 sats | 2 credits |
| Read the funded card at POS | 100 sats displayed | 2 credits displayed |
| Pay at POS | 15 sats spent, 83 left | 1 credit spent, 1 left |
| Add value from Wallet Send | 100-sat retry reported successful | Incoming payment reported successful |

The Cash balance fell by 17 sats on the 15-sat sale. The Clear payment
settled without a fee. The last row records the operator’s confirmation.
A final balance read and a further purchase using the added value were
not recorded in this test.

## What the limit test taught us

The first attempt to add 100 sats to the remaining 83 failed at review.
The proposed 183 sats exceeded the original 100-sat ceiling. No payment
was sent. A read-only quote for 10 sats succeeded with a 2-sat fee.

The pilot then raised the maximum **resulting balance** to 10,000 sats
and 1,000 ImagineIF credits. Each enabled Clear mint and unit has its
own ceiling. Enabling one does not enable other issuers. Funding and
checkout fee caps stayed at 4 sats and 1 credit. These are pilot settings,
not universal limits. The sender covers the quoted incoming fee separately.

## How the two directions share one balance

- **Incoming.** Wallet Send recognizes a gift credential and verifies the
  active card on its home server. The sender reviews the net amount,
  issuer, fees, fixed deadline and return terms. A single-use confirmation
  authorizes one recoverable Acorn transfer. Only confirmed delivery adds
  spendable value.
- **Outgoing.** The gift Acorn pays the merchant’s original Lightning
  invoice or Clear request. A confirmed purchase records first use.
  Neither a purchase nor an incoming payment extends the term.
- **Recovery.** An incoming transfer and a purchase compete for the same
  reservation. An uncertain transfer holds the gift and the sender’s
  spending until reconciled. PostgreSQL revision `0006_timed_gifts`
  records the movements. Acorn retains the transfer journal. The pilot
  required no schema migration.

A separate **isolated PostgreSQL trial** used a contributor different
from the giver. It added Cash, interrupted a Clear transfer after the
mint processed it, recovered the original operation and rejected a
replayed confirmation. The reconstructed balance covered a simulated
purchase larger than the initial Cash allocation. See the
[deployment and recovery procedure](073-allocation-cards.md#deployment-and-recovery).

## What remains open

Under the [lifecycle rules](062-gift-lifecycle.md), any unredeemed
remainder is owed to the **original giver**, including later contributions
and partially spent balances. Personal redemption and automatic return
still need production integration. A collection-only card also needs
server-enforced restrictions on spending and redemption. An ordinary
gift remains spendable by anyone with a working copy of its credential.
