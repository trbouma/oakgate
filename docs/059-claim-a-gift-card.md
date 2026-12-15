# Claim a gift card as your OakGate wallet

**059 · Phase 6 proposal · Not yet available**

Bob receives a [gift card from Alice](058-wallet-holder-gift-card.md)
loaded with 10,000 sats. He spends 2,500 sats before he has an OakGate
account. Later, he wants to receive payments and manage the remaining
7,500 sats from his phone.

**Bob should be able to register and open the same Acorn.** He keeps its
keys, remaining balances and history. There is no sweep, second wallet or
claim transfer fee in this proposal. Alice's wallet and existing cards stay
unchanged. Registration is optional for spending at a participating POS.

## First valid claimant wins

An ordinary writable NFC card carries the bearer credential. There is no
sealed code, special packaging or separate claim secret. While the wallet
is in the **bearer** state, anyone with a working copy can spend from it
or try to claim it with an eligible OakGate account.

**The first valid claim that OakGate commits wins.** Tapping first, signing
in or opening the review screen does not reserve the gift. Once the wallet
is **claimed**, it can never return to bearer status or be claimed again.
This rule belongs to the wallet and survives card replacement, account
recovery and loss of a binding.

### What Alice and Bob need to know

OakGate cannot distinguish the original tag from a copy or establish who
Alice intended to receive it. Alice could retain a copy. A reader could
copy the credential during a purchase. A finder or someone holding a copy
could claim the wallet before Bob, even while Bob has the physical card.
Signing in identifies the account asking to claim it. It cannot resolve
that risk.

Show this warning before Alice funds the card and at handoff. Recommend
a low-value pilot with explicit limits. A payment receipt, a PIN or a POS
session alone gives no claim rights.

> **Treat this gift like cash.** Anyone with this card or a copy could
> spend its balance or claim the wallet first. If you want to keep the
> wallet, claim it promptly. A successful claim disables all copies of the
> original credential.

## What Bob does

1. **Choose Claim a gift card.** Offer this on the welcome page and beside
   **Create** and **Connect** after sign-in. Bob opens the Android wallet
   or starts at the issuer's OakGate site.
2. **Register or sign in.** Bob uses Keycloak and checks the account shown.
   Registration leaves his wallet slot empty. If he already has a wallet
   or pending setup, stop here and let him switch accounts.
3. **Tap the card.** OakGate checks the active, unexpired gift credential
   against an unclaimed wallet. A browser without NFC can hand off to the
   Android wallet using a short-lived reference tied to the same account.
   No POS app or claim code is needed.
4. **Review and confirm.** Show the selected account, current balance of
   each asset, custody terms and history implications. Require fresh
   authentication for the same account and explicit consent. If a payment
   changes the balance, show the new amount for approval.
5. **Open the existing wallet.** Once OakGate commits the claim, Bob can
   send, receive and review history. Show recovery guidance. The old
   credential and every copy have already stopped working.

### Example confirmation

> **Claim this wallet?**
>
> This gift has 7,500 sats left. Claiming permanently links the wallet
> and its history to your selected account. Earlier purchases may belong
> to someone else. OakGate will continue to hold the wallet for you.
>
> The gift card and all copies will stop working. You can write a new
> payment credential to this same card afterward.
>
> **Claim this wallet** · **Keep using the gift card**

OakGate must not disclose the winner's identity or later activity to the
giver or other claimants. Review which historical details a claimant can
see before a pilot.

## Optional second tap — keep the same physical card

> **Your wallet is registered.** Would you like to use this card for
> payments from your personal wallet?
>
> **Rewrite this card** · **Finish without a card**

Bob can put the phone down here. His claim is complete either way.

1. If Bob chooses to rewrite, authenticate him as the bound wallet holder.
   Ask him to tap the original card again. Check that its retired credential
   corresponds to this claim before offering to overwrite it. Refuse an
   unrelated active card. The old credential can identify the card for
   this check but cannot authorize reissue.
2. After Bob confirms the overwrite, issue a fresh, inactive **personal**
   payment credential for the same Acorn. The Android wallet writes it
   and reads it back. Activate it only after OakGate verifies the match.
   Card login remains a separate opt-in.
3. If the tag is locked, the write fails or verification is interrupted,
   keep Bob's wallet registered. Check the server's outcome before retrying.
   Revoke any unfinished credential before replacing it. Never reactivate
   the old bearer credential. Bob can continue using the wallet or approve
   normal POS pairing of a replacement personal card.

Rewriting changes the credential on the plastic. It moves no funds and
creates no new right to claim. Copies made before the claim stay invalid.
The new personal credential is still copyable, so ordinary card loss and
revocation rules apply.

## Exceptions and recovery

| Situation | Expected outcome |
| --- | --- |
| Account already has an active or pending wallet | Preserve both wallets. No automatic replacement or merge. Preferences alone do not occupy a wallet slot. |
| Gift has a zero balance | Show zero. The wallet remains eligible if all other checks pass. |
| Card missing, expired, revoked, invalid or already claimed | Give a generic failure and support guidance. Never disclose the winner or reopen a completed claim. |
| Payment pending or uncertain | Defer completion until the outcome is known. Recheck the balance before confirming. |
| Two valid claims arrive together | Commit exactly one. Reject the other without changing its account. A later tap cannot reverse the result. |
| Connection drops after confirmation | The winning account can recover the committed result on retry. Do not issue another credential automatically. |
| Bob cancels before confirmation | Expire his request. The gift remains usable if still active and unclaimed. |

## Implementation and acceptance checks

- **At issuance**, mark only eligible gift wallets as bearer. Ordinary
  personal cards can never claim a wallet. Keep credentials out of URLs,
  logs, analytics and receipts. The POS can pair personal cards and take
  payments. POS authorization cannot provision, claim or rewrite a gift.
- **At claim**, rate-limit attempts and bind a short-lived, single-use
  challenge to the authenticated account, session, wallet and credential
  generation. A normal payment or balance tap never initiates a claim.
- **At commit**, serialize claims against setup, replacement and debits.
  Block new debits during finalization. Recheck eligibility, fresh consent,
  unclaimed state, card validity, account availability and unsettled
  payments under lock. In one transaction create the binding, permanently
  record the claimed state, revoke all pre-claim credentials and invalidate
  other claim requests. A failed transaction must leave no partial changes.
  A missing binding after claim must stop access for investigation.
- **After commit**, race two claimants and a debit in tests. Verify one
  winner and unchanged Acorn identity, encrypted custody and settled
  balances across restart. Test a lost response, skipped rewrite, interrupted
  write and successful rewrite. Confirm that old copies fail for payments,
  balance checks and claims, and that the new personal card cannot claim.
  Rehearse recovery without reviving a spent claim or revoked credential.

[Revision 0003](057-bearer-storage.md) permits only equal account and owner
keys and pending unbound bearer wallets. A future migration must support a
distinct account key pointing to a stable bearer owner while retaining both
uniqueness rules. Update the resolver, startup checks, recovery and NFC
authorization together. Never rename an encrypted owner or infer ownership
from an email address. See the [bearer Acorn proposal](051-bearer-acorns.md).
