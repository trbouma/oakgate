# Gift transfer and settlement capability audit

**064 · 15 December 2026 · Phase 5C.1 · Recoverable partial funding**

**Keep live gift funding disabled.** OakGate now quotes the giver's
chosen amounts, allows a separate fee cap for each asset and retains
the giver's change. The settlement trial exercises the new internal
code with disposable Acorns. No application route or worker submits a
payment, and preparing a gift still moves no funds.

This covers [funding](061-android-create-gift-card.md),
[redemption](059-claim-a-gift-card.md) and
[unused-gift returns](062-gift-lifecycle.md). OakGate's Poetry lock and
installed Acorn package both resolve to
[b703f84](https://github.com/trbouma/safebox-acorn/commit/b703f84f9939ac07ae0a7a2370e803361a85bc97).

## Funding and settlement

1. The internal `quote_prepared` helper in `app/gift_funding.py` looks
   up the authenticated funder's initialized provision. It rechecks the
   ownership binding, pending unbound gift, sealed plan, operator limits,
   relay allowlist and public identities. It opens both Acorns through
   `AcornBackend`. A preview grants no authority to spend.
2. `GiftFunding.plan` quotes Cash through `quote_cash_funding` at the
   configured mint and Clear through `quote_clear_funding` for each
   exact mint and CMU. Check every amount, fee cap and mint's NUT-09
   support before any submission. Each leg must fit one keyset. An
   unsupported plan stops without falling back to ordinary Send.
3. Bind each operation ID to the provision and asset. Acorn binds the
   source, destination, quote and relay at submission. Keep the original
   plan private. Only `send_recoverable_funding` funds the gift.
   Redemption and expiry use full sweeps from the gift.
4. If the mint response is lost, reopen the encrypted journal and use
   `resume_sweep` with the same ID. Target only the recorded event,
   preserve the normal inbox cursor and verify settlement through
   `reconcile_sweep`. Repeated recovery must preserve the event ID
   and mint swap count. Never issue a second payment to resolve uncertainty.
5. Require distinct confirmed events for every planned asset. A missing
   Clear signature after Cash settles keeps the whole gift unavailable.
   Recover only the unresolved leg. A confirmed batch is one prerequisite
   for activation. Card verification and durable lifecycle controls remain
   separate requirements.

## Isolated trial results

Each case starts with 16 units of each selected asset in the giver's
wallet. The gift and holder start empty. The lifecycle model chooses
either redemption before the deadline or return to the giver at expiry.

| Asset | Giver retains after funding | Gift receives | Final recipient receives | Total fees across both transfers |
| --- | ---: | ---: | ---: | ---: |
| Cash | 7 sats | 5 sats | 1 sat | 8 sats |
| Clear, per mint | 8 credits | 8 credits | 8 credits | 0 credits |

The simulated Cash mint charges one sat per input. Funding and disposition
each cost four sats in this fixture. On expiry the giver ends with eight
sats, including the seven retained at funding. On redemption the holder
gets one sat and the giver keeps seven. These figures depend on the mint
and proof set.

The eight round trips cover both dispositions for Cash, one Clear mint,
two Clear mints sharing a unit, and Cash plus both Clear mints. Further
tests cover insufficient funds, a stale fee quote, missing restore
support, separate gift IDs, interrupted mixed settlement and lost
publication or confirmation acknowledgments. The stored-provision
preview has separate disposable SQLite coverage.

The suite uses installed Acorn code and sibling mint and relay fixtures.
Network connections are blocked in the settlement trial. Cash storage
and locks are simulated. The encrypted Acorn journal is real. The
approved OakGate plan and lifecycle decision remain in memory. No
existing wallet, operator database, physical card or production endpoint
participates in these tests.

### Separate live Acorn evidence

[Acorn's recovery report](https://github.com/trbouma/safebox-acorn/blob/b703f84f9939ac07ae0a7a2370e803361a85bc97/docs/OUTBOUND-SWEEPS.md)
covers interrupted funding and return swaps in separate runs. In the
partial funding runs Cash retained three sats of change from an eight-sat
input and delivered three sats. One sat returned after the round trip's
four sats in fees. One ImagineIF Credit returned in full. These were
individual Acorn tests outside OakGate.

## Ordinary transfer capability matrix

The following findings describe ordinary Send and its probes. The
recoverable API requires a journal **before** submission. It cannot
retroactively recover an ordinary transfer.

| Question | Cash | Clear credits |
| --- | --- | --- |
| Can Acorn send directly? | Available via `send_ecash_transfer` with recipient key and relay. | Available via `send_clear_transfer` with recipient, relay, mint and unit. |
| Can one send empty a wallet? | Conditional. A single keyset must cover the gross token and sender fees. A net quote can leave change. | Conditional. Export selects one sufficient keyset within one mint and unit. A combined balance can exceed export capacity. |
| Can we approve exact fees in advance? | `quote_ecash_transfer` returns net, gross and fees. Issuance checks the quote again. | Direct export reports a swap fee afterward. No equivalent guaranteed direct net quote was established. |
| Can the recipient check delivery? | Acorn journals provisional receipts and reconciles with the mint. Inspect the matching confirmed receipt and actual net credit. | Acorn stages receipts and records acceptance with proof and history evidence. Match the exact mint, unit and credit. |
| Can receipt processing resume? | Persistent receipts and reconciliation exist. Test crashes around mint acceptance and journal updates. | Tests cover delayed proof visibility and a journal failure after proof publication. |
| Can we safely repeat an uncertain send? | No demonstrated guarantee. A nonce is carried, but calling send again issues a token again. | No demonstrated guarantee. Direct send exports before publishing and has no caller-supplied operation ID. |
| Can we certify an empty source? | A balance read alone cannot rule out stale state, outstanding receipts or residual proofs. | Enumerate all mint/unit/keyset balances and pending receipts. An empty list alone cannot establish finality. |

## What the probes found

### Cash — quote the net amount and check the residual

Using one synthetic 16-sat proof, we requested every positive net amount
from 1 through 16. The stub mint advertised the same input fee rate for
source and output. At zero fees Acorn quoted a 16-sat debit for 16 sats
received. At 1,000 input fee parts per thousand (1 sat per input) the largest feasible net
was 11 sats with 4 sats in fees, debiting 15. **No single quote consumed
all 16 sats** in that fixture. This is a quote result for that proof set,
not a general fee schedule or a completed transfer.

A separate diagnostic set a test object's proof list to empty after a
16-sat read. `get_balance()` still returned 16. In the pinned method the
assignment to the cached balance occurs inside the loop. This artificial
mutation does not establish a failure after a normal wallet reload.
Add an Acorn regression for the empty list and verify a fresh load after
a full debit before using zero as one retirement check.

### Clear — spendability depends on the keysets

A fixture with 4 and 6 credits in two keysets of the same mint and unit
reported 10 available. `export_clear_token(10)` refused before a swap.
This matters because [preparation](060-wallet-provisioning.md) explicitly
aggregates those balances. A valid draft can still be impossible to fund
in one send. Check a non-mutating transfer plan before writing a card and
again before approval. Never probe feasibility by exporting a live token.

Direct Clear export persists replacement state and outgoing history before
the wrapped event is published. An exception can leave exported value
without confirmed delivery. The payment-request path has separate fee
logic. Its checks do not establish direct-send net amounts. Test nonzero
fees on both sides, keyset rotation, issuer restrictions and loss of the
relay response. Disable unsupported assets before acceptance of funds.

## Where evidence is lost

- **OakGate sender.** In `app/send.py` a guarded update claims a prepared
  outgoing payment. Unresolved sends block further payments and exceptions
  lead to review. The call awaits `AcornBackend.send_payment` without
  retaining its returned event ID. The adapter in `app/wallets.py` passes
  the payment ID as the Cash nonce and returns an event ID for either
  direct route. It drops the Clear fee and history reference. Even storing
  these results would leave a crash window before the method returns.
- **Acorn sender.** Cash calls `issue_token` before publication. Clear
  calls `export_clear_token` before publication. A new call can consume
  additional proofs. A client timeout, source debit or relay acknowledgment
  cannot authorize either a second send or a successful settlement.
- **Acorn receiver.** Correlate the expected event with
  `get_continuity_receipts` and `mint-confirmed` for Cash, or
  `get_clear_receipts` and `accepted` for Clear. Check actual net value,
  destination and asset against the immutable intent. Retain evidence
  independently of inbox cleanup. Exercise two equal simultaneous amounts
  to rule out matching by amount or time alone.
- **OakGate receiver.** `app/ecash.py` polls active wallets. A pending
  gift is deliberately excluded. Add a narrowly scoped settlement path
  for that exact pending owner without opening sign-in, spending or
  ordinary inbox polling. Aggregate accepted counts cannot activate a card.

## Required behavior by operation

| Operation | Source → destination | Completion gate |
| --- | --- | --- |
| Funding | Personal → verified pending gift | Confirm every approved net amount independently. Activate once. Never activate a partial gift. |
| Redemption | Gift → winner's new or existing personal Acorn | Fix one winner, fence the card, confirm all remaining assets and verify an empty, settled source before retirement. |
| Expiry | Unused gift → original funding Acorn | Resolve earlier purchases first. Lock the original destination. Reconcile as for redemption, including any fees or residual value. |

For a mixed gift, confirm Cash once and interrupt Clear. Only reconcile
the unresolved Clear leg. Keep funds recoverable and the card inactive.
If a disposition leaves a residual balance, a mint is unavailable or a destination cannot
be verified, retain the obligation for review. Do not silently discard
dust, charge a different wallet or destroy custody material.

## Next engineering work

[Phase 5C.2 storage](065-gift-storage.md) adds an optional offline
migration and an encrypted approval snapshot. [Phase 5C.3](066-gift-funding-recovery.md) exercises funding and
restart recovery against that storage in isolation. Before going live
we still need to complete the following checks.

1. Verify the card generation, expiry terms and approved amounts under
   an exclusive spending reservation. Serialize ordinary spending with
   gift funding and recheck the personal and gift identities.
2. Demonstrate durable recovery across worker restarts using the original
   Acorn journal. Test stale leases, ambiguous outcomes and late receipts.
3. Rehearse concurrent claims, checkout, expiration and retirement before
   enabling any writer. Keep live gift funding disabled.

## Reproduce locally

Use matching sibling checkouts and installed development environments.
Run the settlement suite explicitly from OakGate. It imports Acorn
from OakGate's virtual environment before loading the sibling fixtures.

~~~sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q trials/test_gift_settlement.py
.venv/bin/python -B -m pytest -p no:cacheprovider -q \
  tests/test_acorn_boundary.py tests/test_gift_funding.py tests/test_gift_provisioning.py tests/test_gift_lifecycle.py \
  tests/test_send.py tests/test_ecash.py tests/test_clear.py tests/test_clear_payments.py \
  tests/test_clear_routing.py tests/test_clear_transactions.py

cd ../safebox-acorn
.venv/bin/python -B -m pytest --noconftest -p no:cacheprovider -q \
  tests/unit/test_ecash_sender_fees.py tests/unit/test_clear_wallet_state.py \
  tests/unit/test_continuity_payments.py ../oakgate/trials/gift_transfer_audit.py
~~~

On 15 December 2026 all 15 isolated settlement cases passed. The
stored-provision test also passed. The Acorn characterization cases
exercise limitations of ordinary Send, independently of the funding API.
