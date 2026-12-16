# Write and verify an inactive gift card

**067 · Phase 5C.4 · Android wallet 0.4.2 pilot · Disabled by default**

A signed-in wallet holder can prepare a gift with Cash, Clear credits or
both, write a writable NDEF card and check the result. The holder
keeps the card. **No money moves.** A verified card cannot pay, disclose
a balance or record, sign in, or be claimed. Funding and activation remain
separate work described in [061](061-android-create-gift-card.md).

## Trying the pilot

On an enabled pilot, open **Your NFC cards → Create or verify a gift card**
in the signed OakGate Android wallet. The hosted page waits for the new
gift capability. A regular browser or an earlier wallet cannot start
writing from the page. There is no Web NFC write fallback.

1. Enter whole amounts within the operator's limits. Leave unused assets
   blank. Confirm the issuer and unit of each Clear credit. **Prepare gift**
   creates an unfunded, pending Acorn. The tab retains a random preparation
   request key for retry. No card credential goes into browser storage.
2. Choose **Write card** on the prepared gift. OakGate tries to open the
   Android writer directly. If the browser needs another tap, choose
   **Open NFC** beside the gift before the countdown ends. This uses the
   same request. Keep the card away until you confirm the native prompt.
3. Hold one writable NDEF card against the phone. A blank card writes
   immediately. If the card contains other data,
   remove it and review the warning. **Overwrite existing data** replaces
   all NDEF records and could destroy access to another wallet. Cancel if
   unsure. To proceed, confirm and tap the same card again within the
   original 30-second reader window. Hold it steady for the fresh read.
   **Card written and verified on this phone** means Android read back
   matching data. Remove the card and wait for confirmation from OakGate
   beside the gift. The card remains inactive and unfunded.
4. If interrupted, select **Verify same card**. This is a read-only tap.
   To abandon an unfinished credential, explicitly confirm **Replace card**. Replacement immediately invalidates the prior generation,
   even if the new write fails. Replacing a credential does not itself erase the old tag. Verified
   gifts cannot be replaced in this pilot.

## Isolation and trust

The existing wallet-v3 port negotiates an additional `gift_probe` /
`oakgate-gift-v1` capability. The dedicated foreground activity accepts
only a short-lived request from that port. Its intent contains a random
UUID. Send and record sharing continue using the existing reader. POS
issuance, verification, NFC login and card payment paths are unchanged.

The single NDEF MIME record is `application/vnd.oakgate.gift`. Its
100-byte payload contains the OGG1 prefix and 96 random bytes. No keys,
balances, identity or account identifiers are written. The native writer
requires separate confirmation before replacing an existing NDEF message,
including multiple records. The second tap must match a request-local
SHA-256 digest of the tag ID and serialized message. The digest is never
sent to OakGate. This guards against accidental swaps, not cloning. Tags
without a stable ID cannot use overwrite. Locked or undersized cards
cannot be written. The writer never formats a tag. An exact existing
match needs no rewrite. After writing, it reads from the tag again before
returning matching bytes. A retry receives only the SHA-256 fingerprint.
Reader cancellation and channel loss invalidate pending requests. A write
already in progress can still reach the card. Verify before replacing it.

OakGate validates the wallet session, form token, origin, explicit binding,
pending provision, operator limits and absence of funding approval.
Each 60-second challenge is bound to the session, owner, gift, purpose
and generation. A new challenge replaces the previous one. A mismatched
read consumes its challenge. The native operation lasts at most 30 seconds.
The server checks the returned bytes against the sealed credential.
This detects accidental mismatches. A client that received the original
write bytes could echo them. This is neither hardware attestation nor proof
of exclusive possession. Do not use this result alone to authorize funds.

## Deployment boundary

Keep both `OAKGATE_GIFT_PREPARATION=false` and `OAKGATE_GIFT_NFC=false`
on the live service until a pilot is separately approved. No schema changes
run at startup. The optional [SQL installer](https://github.com/trbouma/oakgate/blob/main/scripts/gift-nfc.sql) creates
a separate `gift_nfc.issuance` table with references to the provision and
original wallet. It stores an encrypted credential, fingerprint, generation,
challenge digest and timestamps. It leaves the public 0005 schema, personal
card registry and settlement permissions untouched. Include this schema
in backups and test restoration with the matching custody key and roles.

For a separately authorized pilot, rehearse on a disposable database first.
Use a schema owner with database CREATE and REFERENCES privileges. Supply
the actual restricted runtime role via psql and a protected connection.

~~~sh
psql -X -v runtime=oakgate_runtime -f scripts/gift-nfc.sql
~~~

The pilot also requires explicit wallet resolution, PostgreSQL 0005,
the configured wallet signing certificate association at oakgate.safebox.dev,
per-asset gift limits and both feature flags. Enabling the flags exposes
the pilot to eligible wallet holders on that instance. App capability
negotiation controls the UI, not authorization of HTTP clients. No
funding worker credentials are required. Restart with the NFC flag off
to remove the routes while retaining issuance records.

## Verification

~~~sh
.venv/bin/python -B -m pytest -p no:cacheprovider -q trials/test_gift_nfc.py
node --test tests/*.test.cjs
cd android
./gradlew --offline :app:testDebugUnitTest :pos:testDebugUnitTest :app:assembleDebug :app:assembleRelease
~~~

The disposable PostgreSQL trial uses simulated wallet data. Browser tests
simulate the port. Android unit tests simulate tag I/O. Test the signed wallet
on a physical NFC phone with a disposable blank card, a locked tag, an
occupied test tag, early removal, cancellation, same-card retry and
replacement. Confirm the old wallet reader and POS flows still work.
