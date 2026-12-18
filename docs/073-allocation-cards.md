# Allocation cards and incoming payments

**Allocation Card** is an umbrella term for a card linked to an Acorn with
rules about who can add value, spend it, keep it and receive the remainder.
The NFC card presents a credential. The Acorn holds the funds.

| Example | Who adds funds? | What can the bearer do? | Where does the remainder go? |
| --- | --- | --- | --- |
| Distribution card | An aid agency | Spend under the program rules | Back to the agency at expiry |
| Gift with incoming payments | The giver and other wallet holders | Spend, with personal redemption planned | Back to the original giver at expiry |
| Collection card (proposal) | Donors | Present the card for donations only | To the designated organization |

[Meet Mina and Ruth in The Little Orange Box](user-experiences/little-orange-box.md)
or [explore the receive-only design](076-collection-cards.md).

## Who can end an allocation early?

[Revocable allocations](075-revocable-allocations.md) would let the
original giver disable a card and reclaim the unspent balance, including
later contributions, until a personal wallet wins redemption or the
gift expires. These terms must be disclosed in advance. The live pilot
does not grant this right to existing gifts.

## A Halloween collection box

A charity gives volunteers NFC cards for a neighbourhood fundraiser.
At a doorstep, a neighbour opens Send and taps the volunteer’s card.
The review shows the verified charity, the campaign, the closing date,
the donation and any fees. The neighbour confirms and receives a receipt.
The volunteer can collect the next donation without handling cash.

Like the small Halloween collection boxes children used to carry, the
card gives the volunteer a way to collect money for someone else.
A lost or copied card must never give its holder a way to withdraw it.
A replacement card could redirect a donation, so donors need a verified
beneficiary on the review screen before they confirm.

**Do not use a gift card as a sealed collection box.** Its bearer can
spend the proceeds. A future collection policy must bind the beneficiary
at issuance, deny purchases and personal redemption on the server, and
allow an empty collection to start. Closing the campaign must stop new
donations, reconcile outstanding transfers and verify the delivery to the
beneficiary. A collector must never be able to redirect that delivery.

## Wallet to gift pilot

The optional incoming payment flow covers active, unexpired gifts on the
same OakGate server. Choose Cash or a Clear credit in **Send**, use
**Automatic**, scan the gift and enter a whole amount. Leave the comment
empty. The review shows the issuer, unit, net amount, fee, total debit
and fixed UTC deadline. Confirm the return terms explicitly.

Suppose a giver issues 50 sats and a neighbour adds 20 sats. After a
purchase that costs 15 sats including fees, 55 sats remain. If the balance
stays on the card until expiry, the original giver is due the full 55
sats before any return costs. The neighbour receives no refund. A payment
does not change the giver, count as the bearer’s first purchase or renew
the deadline. Under the redemption design the holder could instead move
the remainder into a personal wallet before expiry.

The pilot records the balance owed. Automated return and personal
redemption are separate work. The server must not promise completed
delivery until it has verified the receiving Acorn.

## Deployment and recovery

- Use revision 0006 with the existing funding journal, funding roles and
  POS checkout role. No new database grant or schema change is required.
  Deploy the updated wallet server to all writers before enabling
  `OAKGATE_GIFT_RECEIVE=true`. The default is off. Gift funding and
  gift POS support must also be enabled. Use Wallet 0.6 for native NFC
  or a compatible Web NFC browser. The POS APK is unchanged.
- Back up PostgreSQL and the Acorn journal together. Rehearse with
  disposable wallets. The configured gift limit applies to the resulting
  balance per mint and unit. The sender covers the quoted fee within the
  funding cap. Inactive, empty, expired and closed cards cannot receive.
- The single-use review expires after two minutes. A new review is required
  after an intervening movement. A credit occupies the same exclusive
  reservation as a purchase. Each credit has its own journal operation.
  Only confirmed delivery adds to the balance. Uncertain outcomes block
  competing spending, redemption and return, including across expiry.
- List held incoming transfers with `python -m app.gift_recovery pending-credits`.
  Keep the identifiers private. Stop application writers, verify the original
  database and journal pair, then use
  `python -m app.gift_recovery reconcile-credit OPERATION --writers-stopped`
  in the configured operator environment. This releases a provably
  undispatched hold or resumes the recorded Acorn transfer. Missing
  evidence after dispatch requires investigation. Never send a replacement.
- To pause, turn off the receive flag and keep the updated server running.
  Older code cannot replay incoming reservations or enforce the sender hold.
  Keep the journal and checkout credentials available for recovery.
