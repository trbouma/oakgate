# Funding and activating a gift card

Phase 5C.6 adds an optional action to the [Android gift card page](067-android-gift-nfc.md).
The default remains preparation and card verification only. [POS gift payments](070-pos-gift-payments.md) have a separate switch.
Redemption and automatic returns are separate work. Keep live funding off
until there is a tested way to use and recover the value.

## Wallet flow

1. Open **Your NFC Cards → Gift cards** in the Android wallet. Write and verify a
   gift or select a verified draft. A draft has no funds.
2. Choose 7, 30 or 90 days and tap **Fund & activate**. Review the net gift,
   fee and total debit for each mint and unit. Cash and Clear do not share a
   fee budget. Declining the review does not authorize a transfer.
3. Confirm and tap the card when prompted. OakGate uses the existing
   `verify_gift` reader. Funding never writes the tag. If you used one card for
   several drafts, select the last gift actually written to it. An older
   verified draft cannot be funded with a different credential.
4. Wait for **Funded** and the expiry date. The term begins at activation.
   Amounts shown are the original allocation. The page does not report the
   recipient's spending. Anyone who copied the credential has the same
   bearer access. The session challenge prevents replay of a review but
   ordinary NDEF records cannot prove a unique physical card or a fresh tap.

If interrupted, reload the same gift. **Review & resume** uses the original
terms, operation IDs, journal and recipient. Previously confirmed transfers
are checked again. Pending transfers are reconciled before any outstanding
debit. A new review and card check can authorize outstanding amounts after
the old authorization expires. This never changes the original quote.
A stale or unrecoverable quote may need operator intervention. Never create
a replacement to resolve an uncertain transfer.

## Operator setup for an isolated pilot

Use a disposable wallet, mints and relay first. No additional schema revision
is required after 0006. Leave the application runtime grants intact.

- Require explicit wallet resolution, PostgreSQL 0006, the Android wallet
  association, the gift NFC schema, preparation, NFC, payments and valid
  gift limits. Keep `OAKGATE_GIFT_FUNDING=false` during setup.
- Create two dedicated LOGIN roles without memberships, ownership or elevated
  privileges. As the schema owner run `psql -v approval=gift_approval -v worker=gift_worker -f scripts/gift-activation.sql`
  against the intended database. Set `OAKGATE_GIFT_APPROVAL_URL` and
  `OAKGATE_GIFT_WORKER_URL` to the runtime URL with only the credentials
  changed. The first role inserts approvals and sets activation dates.
  The second writes transfer progress. Both are available to the enabled
  wallet process. Restrict access to its environment and database.
- Provide explicit nonnegative integer `OAKGATE_GIFT_CASH_FEE_CAP` in sats and
  `OAKGATE_GIFT_CLEAR_FEE_CAP` in credits per Clear asset. A zero cap requires
  a fee-free transfer. Amount limits apply to the net gift.
- Use a new, separate Fernet key in `OAKGATE_GIFT_JOURNAL_KEY` and a durable
  file in `OAKGATE_GIFT_JOURNAL`, e.g. `/app/data/gift-journal.sqlite3`.
  For the first installation only, initialize the file as the wallet service
  user with Acorn's `TransferJournal(path, key, create=True)`. Never recreate
  a missing journal for an existing deployment. Use a single persistent
  journal shared by the wallet and recovery command. Back up the database
  and journal together with writers stopped. Protect their keys separately.
- Set `OAKGATE_GIFT_FUNDING=true` only for the intended pilot and recreate the
  app. The switch applies to all eligible users of that instance. Missing
  configuration, incorrect role grants or a journal that fails its opening
  check disable the controls at startup. Disable the flag and recreate the
  app to stop new reviews. Preserve the original journal and access for
  [operator reconciliation](066-gift-funding-recovery.md).

## Verification

Run from the repository with local PostgreSQL tools and sibling Acorn test
fixtures available.

```sh
poetry run pytest -q trials/test_gift_activation.py trials/test_gift_nfc.py tests/test_acorn_boundary.py
node --test tests/gift-nfc.test.cjs
```

The trial runs the HTTP routes against a disposable PostgreSQL cluster,
the installed Acorn package, local mint fixtures and a simulated card.
It exercises Cash, Clear, two issuers with the same unit, one-use reviews,
wrong-card rejection, interruption and delayed balance visibility.
Before a physical pilot, check the Android handoff, cancellation, wrong
card and a successful read. Verify that all approved net amounts arrive
exactly once and ordinary wallet and POS cards still work.
