# OakGate POS 0.6 · Native NFC on Android

**14 December 2026 · Physical pilot passed across five workflows**

A Samsung SM-G970W served as the POS terminal. A second Samsung SM-S911W
served as the wallet device. The operator issued a card, read it back and
used the terminal to check a balance, present a record and accept payment.
The trial used the live OakGate services on Beelink. The signed 0.6 APK
preserves the version with all five native operations.

## Physical acceptance record

| Operation | Build tested | Observed result | Evidence |
| --- | --- | --- | --- |
| Write | 0.5 | After wallet approval, PIN acknowledgement and overwrite confirmation, the phone wrote the prepared credential. | Device reported `written` at 15:39:33 Toronto time. |
| Read back | 0.5 | A separate tap returned the same bytes as the prepared credential. | Device reported `Read matched` at 15:39:38. The operator confirmed issuance. |
| Available balance | 0.6 | The terminal read the card and displayed balances after confirmation. | Operator confirmed the balance workflow. |
| Check a record | 0.6 | The terminal accepted the card for a record request and displayed the presentation. | Operator confirmed Check Record. |
| NFC payment | 0.6 | The operator reported that the remaining payment workflow also worked. | Operator report. No independent receipt or settlement audit. |

The issuance checks preceded the 0.6 read extensions. A complete repeat of
all five operations on a fresh installation of 0.6 remains useful. Neither
the wallet Send reader nor cross-home interoperability was covered by this
acceptance run. No PINs, card bytes, account identifiers, record contents
or payment amounts are part of this report.

## How a tap reaches OakGate

1. **Terminal and wallet.** The POS APK opens `https://pos.oakgate.safebox.dev`
   in a Chrome Custom Tab. Chrome holds the activated terminal session and
   device signing key. The separate wallet uses OakGate and Keycloak. An
   operator can pair with the wallet through the QR code or the approval link.
2. **Verified browser connection.** Android checks the POS origin's Digital
   Asset Links statement against the package and signing certificate.
   Chrome transfers a private message port from
   `android-app://pos.oakgate.safebox.dev`. A two-way greeting establishes
   the bridge. The app advertises the extra read operations with
   `pos_reads_v1`. Ordinary browsers retain Web NFC where supported.
3. **One foreground operation.** The page sends the purpose and a fresh
   request ID on the port. The launch intent carries only that ID. Android
   claims it once within 30 seconds. The native screen displays the amount
   or requested record for those operations. It accepts one OakGate MIME
   record, `application/vnd.oakgate.card`, with 100–400 payload bytes.
4. **Verification and authorization.** Native code checks capacity and
   writability before overwriting a tag. Issuance requires a separate
   matching read and the server's `card-verify` response. Other reads go
   back to the original visible POS page. It binds the result to the
   pending receipt, record request or balance confirmation and uses the
   existing signed POS operations. A tap on a pending payment can initiate
   a real debit without a PIN.
5. **Wallet operations.** OakGate owns custody, permissions and workflow
   state. Acorn handles user keys, funds and records through OakGate's
   wallet adapter. Stroma handles Nostr. The native POS app does not need
   wallet private keys or a local copy of the Acorn kernel.

See [card issuance](025-pos-nfc-cards.md), [card trust and revocation](029-nfc-card-trust.md)
and [record requests](038-pos-record-requests.md) for the server rules.

## What made native NFC reliable

- Repeated origin callbacks exhausted Chrome's Android service connections.
  The shared host requests a channel once per navigation.
- Launching the native activity caused Chrome to start and then abort a
  navigation. Discarding the request immediately left the reader without a
  command. POS now suspends claims for up to 1.8 seconds while the intent
  is dispatched. A completed page replacement invalidates the old request.
- The activity enables foreground reader mode while connecting, waits for
  explicit write consent and ignores early taps. It prompts for removal
  before releasing the reader. This kept Android's Tag Viewer from taking
  over during the observed read-back.
- The browser tolerates the expected foreground handoff, rejects mismatched
  or expired responses and clears pending work on page exit or session end.
  If a write is interrupted, read the card back before considering a retry.

## Preserved artifact and deployment

| Item | Value |
| --- | --- |
| Signed APK in the repository | `android/releases/pos-0.6/oakgate-pos-0.6.apk` |
| Package and version | `dev.safebox.oakgate.pos` · 0.6 · version code 6 |
| Android | Minimum API 26 · target API 35 |
| APK size | 957,899 bytes |
| APK SHA-256 | `54c778629c0b633ac721426d0b3db0d41952b1a61f3a34917d1552d3d65dfd91` |
| Signing certificate SHA-256 | `7E:F6:41:78:26:0C:5B:13:55:A7:D3:55:39:61:95:C0:CC:86:8E:6A:D2:63:87:D6:8F:67:71:36:BB:F3:12:29` |

The archive is a copy of the signed release output used for installation.
Its v2 and v3 signatures and SHA-256 were verified. The POS phone was
disconnected when the archive was made, so the installed package was not
hashed again. Verify with `shasum -a 256 -c SHA256SUMS` in the release
directory. Build and installation steps are in `android/pos/README.md`.

The APK depends on the hosted POS interface. Beelink used a pilot Compose
override. Before a regular rebuild, deploy the companion POS scripts and set
`OAKGATE_POS_ANDROID_SHA256` to the **certificate** fingerprint above.
Check `/.well-known/assetlinks.json` on the POS origin and confirm the
buttons include **Android NFC**. No private signing material is in the archive.

The live test retained the earlier witness-detail rendering in
`pos/static/records.js` from revision `8b47176`. The repository keeps the
newer witness rendering from `70919d8`. Both versions received the same
NFC changes. The deployed script's SHA-256 was
`8dc709fa1e6ac1c5dfd235ca678320802cbcce5c4a016e94baad66a5e6df8b60`.

## Regression checks

- Android release unit tests passed for POS (8) and wallet (3). POS lint
  reported zero errors and two warnings about the exported Chrome message
  service and Android backup configuration.
- All 52 selected Node tests and 161 selected Python tests passed, including
  the Acorn boundary checks. The synthetic tests cover duplicate delivery,
  wrong purpose, cancellation, stale requests and balance confirmation.
- Treat this as a two-device pilot. Repeat physical acceptance with a test
  wallet and disposable card after changes to Chrome, NFC handoff or the
  server contract. Use a different paying wallet from the receiving terminal
  and confirm the intended amount before tapping.
