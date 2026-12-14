# Android wallet v0.3 · NFC recipient reads

On 14 December 2026 the operator updated a Samsung SM-S911W from wallet
v0.2 to v0.3 in place. The installed APK matched the archive byte for byte.
Chrome verified the wallet origin and opened the message channel. NFC was on.

[Download the wallet pilot](https://github.com/trbouma/oakgate/releases/tag/oakgate-wallet-android-v0.3)

## Physical test record

| Path | Operator result |
| --- | --- |
| Send → Automatic → Read card with Android | Recipient read worked. |
| Records → Share → Share to NFC Card with Android | Recipient read worked. Chrome also displayed a confusing warning about leaving the page. |

These checks cover reading a recipient card. They establish neither a settled
payment nor delivery of a record. A fresh installation remains to be checked.

## Why Chrome warned about changes

The timed share page warns on exit because its automatic stop request depends
on the page staying open. Chrome can interpret opening the Android reader as
an exit. Its generic warning does not establish that edits were lost.

After the phone test, the hosted page was updated to skip the first exit
warning for up to 1.8 seconds during a native reader launch. A visibility
change, cancellation or completion ends the exception. The countdown keeps
running. The existing form still handles recipient review and confirmation.
The updated scripts were verified on the live site. On 14 December 2026 the
operator repeated the NFC record share on the Samsung and confirmed the reader
opened without the warning. Automated tests cover the warning on ordinary exits.

## Architecture and compatibility

The wallet opens `https://oakgate.safebox.dev` in a Chrome Custom Tab and
uses the existing sign-in. The site must authorize the pilot certificate
through Digital Asset Links. The verified message port uses the
`oakgate-wallet-v3` greeting. Only a request ID travels in the intent.
The native reader waits for the matching command, shows its purpose, reads
one OakGate MIME record and asks for removal. The result returns on the port.
Send checks the session before filling the form. Record sharing submits to
the existing server-side recipient review. Ordinary browsers retain Web NFC.
Keycloak NFC login and POS card issuance are separate.

The deployment uses the wallet v0.3 scripts plus the hosted warning fix
(`android-3b`). The APK alone cannot update a hosted wallet.
The release checks included five Android bridge tests, 22 JavaScript tests
and 81 Python tests. Android release lint reported two warnings and no errors.

## Signed build

- App label **OakGate NFC Pilot**, package `dev.safebox.oakgate.pilot.live`, version code 3
- APK SHA-256 `81a669d0686bab2c4b69b79e49b9a2d5e94a4bfc12826e58a9b850c830df3de8`
- Certificate SHA-256 `5D:16:F5:00:18:4E:F9:88:D5:62:A8:09:3F:06:F1:B8:AA:8F:67:C8:72:76:43:49:3D:36:E7:2B:EF:5A:90:82`

Download both assets into one directory. Check the file and compare the
signer with the fingerprint above using Android SDK Build Tools.

~~~sh
shasum -a 256 -c SHA256SUMS
apksigner verify --verbose --print-certs oakgate-wallet-0.3.apk
~~~
