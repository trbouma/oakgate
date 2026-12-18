# Pay with a gift card at an OakGate POS

Phase 5C.7 lets an activated gift Acorn pay the same request that a
personal wallet would pay. This pilot requires the gift and merchant to
be on the same OakGate instance. It is disabled by default.

## At the counter

1. Choose Cash or a Clear asset, enter the amount and select **Create request**.
   On an NFC device, choose **Show QR code** or **Pay by NFC**. Other
   terminals go straight to QR. For Clear, the gift must hold credits
   from the selected issuer in the requested unit.
2. For NFC, present the card when prompted and keep it still until asked
   to remove it. The reader never writes during a payment. Going back,
   stopping the reader or timing out before a supported tap creates no request.
3. Wait for **Received** on the original receipt before delivering goods.
   If the outcome is uncertain, check that receipt before attempting another
   sale. Avoid scanning the QR and tapping a card concurrently.

**This card has no credits of this type** means the card has no credits
from the selected issuer in the requested unit. **Insufficient funds**
means the balance is too low for the amount requested. In either case,
no payment was sent. Try another card on the same request or cancel
and choose a different credit type. If the POS says **Payment needs
review**, check the payment outcome before trying again.

Choosing QR creates the request immediately. NFC waits for a card with
a recognized format before creating the Lightning invoice or Clear request.
OakGate then authenticates the card. A rejected card can therefore leave
an outstanding request. Switching from a displayed QR to NFC reuses it.

The signed terminal request carries the receipt key and card payload.
OakGate retrieves the original payment code from the merchant's stored
receipt. For Cash, the gift Acorn pays that exact Lightning invoice. For
Clear, it pays the single-use request for that merchant, mint, unit and
amount. The displayed QR and NFC share one payment request throughout.
The existing merchant payment monitor determines when the POS shows success.

The cashier has no gift-specific step. The two NFC formats remain
distinguishable to software inspecting the tag. The payment and balance readers accept
gift records. Pairing and record proofs still require personal cards.

## Check a gift balance

Choose **Available Balance**, tap the card, then select **Show available
balance**. The POS shows the gift status and, after activation, the deadline
in the terminal's local time. Use the asset selector to see Cash and each
remaining Clear asset. Clear issuers and units remain distinct.

OakGate calculates the active gift balance from confirmed funding less paid
purchases and actual fees. An inactive, expired or fully spent card shows its
status. During an unresolved purchase the amount stays hidden until OakGate
can confirm the outcome. A balance check creates no invoice, reservation or
first-use record. It does not disclose the donor or the donor's wallet balance.
Select **Done** to clear the display. The result also clears after one minute.

## Pilot configuration

Start with the [activation pilot](069-gift-activation.md), explicit wallet
bindings, PostgreSQL revision 0006 and the gift NFC schema. Keep preparation
and the existing gift limits configured. The POS feature does not require
new funding to remain enabled. Leave both money-moving features off during
deployment. No automatic expiry returns, redemption or retirement worker
is provided here. Use controlled low-value tests only.

- Deploy both the wallet server and POS service. Install a POS build with
  gift payment and balance support (0.9) signed with the existing POS key. The Android
  wallet needs no change for checkout. Compatible Web NFC browsers can
  also read the gift MIME type.
- Create a separate unprivileged LOGIN role for checkout. As schema owner,
  run `psql -v gift_pos=gift_checkout -f scripts/gift-pos.sql` on the
  intended database. Do not grant these permissions to the runtime,
  approval or funding roles. No new schema migration is needed.
- Configure `OAKGATE_GIFT_POS_URL` with that role, pointing at exactly
  the same database as the wallet. Preserve the original durable Acorn
  journal and key from 069. Back up PostgreSQL and the journal together
  with writers stopped. Never create a replacement journal to unblock
  a transaction.
- Configure explicit nonnegative integer `OAKGATE_GIFT_POS_CASH_FEE_CAP`
  in sats and `OAKGATE_GIFT_POS_CLEAR_FEE_CAP` in credits per purchase.
  Zero allows only fee-free purchases. These are separate from funding
  fees. Enable `OAKGATE_GIFT_POS=true` on the wallet server only when
  ready. It applies to all authorized POS terminals on that instance.
  Missing or invalid configuration keeps the gift option unavailable.
- To pause, switch the flag off and recreate the wallet service. Keep
  all records and journal files. Pausing also stops automatic reconciliation.
  Review outstanding holds before switching off.

## Authorization and settlement

Keep POS and ordinary invoice payments enabled. Clear also requires the
merchant's Clear receiver. OakGate checks the signed terminal, active
merchant, pending receipt, verified card generation, gift deadline and
available balance. A gift remains separate from personal sign-in. The
card is a copyable bearer credential and the first valid tap can spend.

A receipt has one card debit attempt across personal, federated and gift
cards. OakGate seals the receipt, code digest, terminal, merchant and
credential fingerprint into the reservation. The gift must cover the
purchase and fees. The fee budget is limited to the lesser of the configured
cap and the balance left after the purchase. Acorn checks the swap quote
before spending. A failed pre-swap check releases the gift hold but does
not authorize a second card debit on the receipt.

For Cash the payment result must match the invoice hash. For Clear,
publication starts merchant processing. The reconciler matches the exact
accepted event, sender and request against the merchant's credit history.
It checks outstanding attempts with saved evidence every ten seconds and
never sends a payment. A confirmed debit records the actual fee and the
first successful use. Any remaining balance keeps its original deadline.

Once a swap may have started, an interruption can leave the gift reserved.
If durable evidence is missing or inconsistent, manual investigation is
required. Never release a hold based solely on elapsed time or retry by
creating a new sale. The funding recovery command in 066 does not resolve
POS payments.

## Offline verification

Run `poetry run pytest -q trials/test_gift_activation.py` from OakGate with
the Acorn sibling fixtures and local PostgreSQL tools available. The trial
uses fresh synthetic wallets and signs actual POS API requests. It exercises
Cash and Clear sales, two Clear issuers, interrupted swaps, duplicate requests,
full Clear spend and expiry. Run `node --test tests/*.test.cjs` for the web
flows and `./gradlew :pos:testDebugUnitTest :app:testDebugUnitTest` from
the Android directory. Physical NFC testing remains a separate step.
