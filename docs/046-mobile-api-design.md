# OakGate mobile API design

**Proposal · 14 December 2026 · Android NFC first**

For the subsequent [wallet pilot results](049-android-wallet-nfc-milestone.md) and the broader [web-first architecture decision](050-web-first-native-capabilities.md), see 049 and 050.

For the implemented POS application and physical acceptance results, see the
[Android POS milestone](047-android-pos-nfc-milestone.md). This proposal
describes the separate wallet experiment.

Keep sign-in, account screens, transaction review and the Acorn kernel on
OakGate. Give Android one initial job, reading an OakGate card when the user
requests it. The first milestone ends when the signed-in Send page can review
the same recipient as the existing Web NFC flow. Use test cards and stop
before sending funds. No new wallet API or mobile login is required for this
experiment. Nothing here announces a deployed Android client.

## First experiment — a native reader for the existing wallet

Open the configured HTTPS home in a browser-backed Android Custom Tab.
Use OakGate's existing browser login, Keycloak redirects, session cookie,
expiry, CSRF checks and logout. The app never reads or copies cookies,
handles passwords, receives OAuth tokens or selects a wallet. Keycloak's
[optional NFC login](027-keycloak-nfc-login.md) remains a separate flow.
A recipient card does not authenticate the person holding the phone.

Today `app/static/send-card.js` and `app/static/record-card.js` already read
NDEF cards in compatible browsers. Measure how often the browser misses a
tap, loses the form or gives an unclear error before adding native code.
The native experiment should improve a specific problem, such as detecting
disabled NFC, handling a card removed during a read, or retrying without
re-entering the amount. Keep Web NFC and manual address entry available.

### One tap from the user's perspective

1. Sign in through OakGate, open Send and choose **Read card with Android**.
   Show this option only after establishing a trusted reader connection.
2. The Android reader displays the home and purpose, checks NFC availability
   and waits for a tap with a visible Cancel button.
3. Return to the original Send form with the entered amount intact. OakGate
   still resolves the recipient when the user chooses **Review payment**.
   Reading a card never submits a payment, shares a record or grants login.
4. On cancellation or failure clear the card selection, retain unrelated
   fields and allow retry. If the session expired, discard the result and
   require a fresh scan after normal sign-in.

### Proposed interface between the page and Android

First test a browser message channel with synthetic data. Evaluate
[Chrome's verified postMessage channel](https://developer.chrome.com/docs/android/post-message-twa)
and [Android NFC reader mode](https://developer.android.com/reference/android/nfc/NfcAdapter#enableReaderMode(android.app.Activity,android.nfc.NfcAdapter.ReaderCallback,int,android.os.Bundle)).
Reader mode needs a foreground activity. The browser owns the screen while
the form is open. Prove that the user can enter a native reader activity
and resume the same page safely. Do not assume a browser message can launch
an activity or that a port survives a background transition.

| Direction | Message | Fields |
| --- | --- | --- |
| Page to reader | `read_card` | Version 1, fresh random request ID, fixed purpose `send_recipient` |
| Reader to page | `card_read` | Same version, ID and purpose, Base64 NDEF record payload |
| Reader to page | `read_error` | Same version, ID and purpose, one of `disabled`, `unsupported`, `cancelled`, `timeout`, `tag_lost`, `invalid_card` |

- Pin one pilot home and approved app signing identity. Verify the app and
  web origin association with Digital Asset Links. Restrict both ends to
  the expected origin and the original page's private message port. Reject
  arbitrary frames, untrusted browser providers and unsolicited requests.
  Never establish a channel on the identity provider's pages.
- Allow one user-initiated request at a time for at most 30 seconds. Bind it
  to the original document, session and purpose. Accept one matching result.
  Discard on navigation, logout, timeout, unexpected backgrounding, process
  loss or a broken channel. Never deliver a pending result to a new page.
  The current Send script resets on visibility loss. Separate the expected
  native handoff from Web NFC cancellation and test both paths.
- Match the existing parser at both ends. Accept exactly one NDEF MIME
  record of type `application/vnd.oakgate.card` with 100–400 payload bytes.
  Send only its opaque payload to the existing `card_payload` form field.
  OakGate must still validate it and enforce the current payment rules.
- Treat card data as sensitive even when encrypted. Keep it in memory only
  for this operation. Exclude it from URLs, external intent extras, clipboard,
  analytics, saved state and logs. Do not expose a generic NFC or JavaScript
  bridge. If origin or page continuity cannot be verified, abandon the read
  and use the existing browser flow.

### Acceptance and scope

Compare Web NFC and native reads on the same physical phones and test cards.
Record first-tap success, time to review, retained form state and recovery
after cancellation. Test disabled NFC, malformed cards, repeated taps, lost
tags, screen lock, switching accounts, expired sessions and navigation to
another origin. Verify that a stale or duplicate result cannot populate a
different form. Confirm normal browser login and logout still work without
the app. Ship only if the native path improves the observed problem and
passes these checks. A feature flag should restore the browser-only flow.

Next consider [record recipient selection](040-nfc-record-sharing.md) with
its own purpose and explicit disclosure confirmation. Treat [POS issuance](025-pos-nfc-cards.md)
as a separate operator feature with pairing, overwrite consent and independent
read-back verification. Phone-as-card emulation is a separate design question.
Never copy an existing [card credential](029-nfc-card-trust.md) to emulate it.

## Deferred alternative — a fully native wallet

The remainder is an optional design for a future native account interface.
It is outside the NFC pilot. Only revisit mobile bearer sessions and JSON
wallet endpoints if independent native screens become a requirement.

### Decision and trade-offs

Keep Acorn on the home instance. Android presents the result of an operation
and asks OakGate to perform it. The browser and Android should use the same
application services, with separate HTML and JSON representations. An eventual
iOS client can use the same resource contracts.

| Component | Responsibility |
| --- | --- |
| Android | Select a trusted home, open the system browser, hold a temporary session, render results and handle interruptions |
| Keycloak | Authenticate the person using the home's configured providers |
| OakGate | Bind the authenticated identity to an owner, authorize each request, manage sessions, custody and durable work |
| Acorn through `app/wallets.py` | Perform all user-key operations, read wallet state and history, and enforce protocol rules using Stroma for Nostr |

This avoids shipping Python and its native dependencies on every handset.
It also means an unavailable home prevents fresh reads and the operator can
access decrypted wallet material. A phone screen lock cannot remove that trust.
Explain this before sign-in. Preserve the [independent recovery design](004-go-independent.md)
and [Mainstay commitments](010-mainstay-principles.md). Mobile sign-in must
never become a prerequisite for independent recovery. Recovery material,
wallet creation, import, export and departure are outside this API.

### Reuse and new work

Today `app/auth.py` serves `/api/me` from a browser session. The browser
callback validates identity and creates a fixed-lifetime session. See
[session authentication and wallet custody](044-session-authentication-and-wallet-custody.md).
The account and transaction pages in `app/wallet_routes.py` already resolve
the owner and call the wallet service. Keep those browser contracts intact.

Add a separate FastAPI router under `/api/v1`, a mobile session dependency
and explicit response models. Extract shared owner lookup and cash history
normalization from the page logic. Do not scrape HTML, serialize session or
custody dictionaries, or accept POS credentials as wallet access. Keep
browser cookie and CSRF checks unchanged. Mobile requests use a bearer
credential exclusively. A browser cookie alone always fails on protected routes.

### Home selection and sign-in

Start with one operator-configured HTTPS home and one registered Android
build. Display the origin before sign-in. Later, a QR code may suggest a home
from a trusted directory. Require explicit confirmation and a verified binding
between the home, client and return address. A QR code cannot choose an issuer,
supply credentials or authorize a redirect. Never forward credentials across
origins. Switching homes ends the previous session and clears its local state.
A [satellite](037-home-and-satellite-instances.md) does not acquire custody
through this interface.

#### Proposed browser handoff

Keep OakGate as the existing Keycloak client. OakGate brokers a separate
one-time handoff to the app. This preserves the existing issuer and subject
mapping and avoids giving Android an upstream token. The cost is a new
security-sensitive handoff that needs review before rollout. Prefer a maintained
authorization library for code and PKCE handling. This narrow protocol does
not claim to implement a general OAuth authorization server.

1. Android generates fresh random state and a PKCE verifier for each attempt.
   It opens the system browser at `GET /api/v1/authorize` with `client_id`,
   `redirect_uri`, `state`, `code_challenge` and `code_challenge_method=S256`.
   Use a verified HTTPS Android App Link and exact registered redirect matching.
   Reject unknown clients or redirects locally without redirecting.
2. OakGate stores a short-lived login transaction bound to the home, client,
   redirect, state and challenge. Run the existing Keycloak authorization
   flow with its own independent state, nonce and PKCE checks. Bind the
   callback to this browser transaction and a distinct mobile purpose.
   Leave ordinary web, recovery and NFC callbacks unchanged.
3. After identity validation, show the home and account in the browser and
   require confirmation before continuing to the app. Protect confirmation
   against CSRF. On approval, return only an opaque single-use code and the
   original state to the registered link. On cancellation return `error=access_denied`
   and state. Never put a session token or wallet data in the URL.
4. Android verifies the return link and pending state. It posts JSON to
   `POST /api/v1/session` with `client_id`, `redirect_uri`, `code` and
   `code_verifier` at the original home. OakGate verifies all bindings and
   atomically consumes the code. Concurrent exchanges yield one success at
   most. Discard interrupted attempts and restart sign-in if the response is lost.
5. Return HTTP 200 with `{"token_type":"Bearer","access_token":"<opaque>","expires_in":900}`.
   Android keeps the token in memory and sends `Authorization: Bearer <opaque>`.
   App process death or expiry requires a new handoff. No embedded client
   secret, refresh token or persistent wallet cache in the pilot.

Use [native app guidance](https://www.rfc-editor.org/rfc/rfc8252.html) and
[OAuth security best practices](https://www.rfc-editor.org/rfc/rfc9700.html)
for browser use, PKCE and redirect protection.

#### Session policy

Proposed defaults are five minutes for login, 60 seconds for code exchange
and 15 minutes absolute for the mobile session. Store only hashes of random
codes and bearer tokens as lookup keys in a separate Redis namespace. Bind
each session to the validated owner, home, client, expiry and server-granted
permissions. Grant only `profile:read` and `cash:read`. Fail closed if the
session store is unavailable. An expired or revoked token yields 401.

Resolve ownership using the existing `identity_key` over validated `iss` and
`sub`. Never link by email, handle, upstream provider, phone identifier or
client-supplied npub. Recheck the current wallet binding and active status
on each wallet read. Invalidate sessions on account disablement or wallet
reassignment. Require an authenticated way to revoke all mobile sessions
from the web account before wider rollout.

`DELETE /api/v1/session` invalidates the current token and returns 204.
Clear local credentials and private views even if logout fails. Explain that
offline logout leaves the remote session valid until expiry or revocation.
Mobile logout leaves browser and Keycloak SSO sessions intact. Always show
the account confirmation on a subsequent handoff.

### Read-only resource contract

All paths below are relative to `/api/v1`. Return HTTP 200 JSON for successful
reads and `Cache-Control: no-store` on all mobile responses, including errors.
Set `Referrer-Policy: no-referrer` on handoff pages. Never redirect resource
requests to an HTML login page.

| Request | Permission | Result |
| --- | --- | --- |
| `GET /me` | `profile:read` | Display name and wallet connection state |
| `GET /wallet` | `cash:read` | Current active wallet's cash balance in sats |
| `GET /transactions?limit=5` | `cash:read` | Recent cash history, newest first, default 5, range 1–10 |

#### GET /me

~~~json
{
  "display_name": "Sam",
  "wallet": {"state": "active", "npub": "<public npub>"}
}
~~~

Prefer the owner's configured handle, then the authenticated display name.
For an unconnected account return `{"state":"unlinked","npub":null}` in
`wallet`. Map other non-active bindings to `unavailable` with a null npub.
Show a link to the home's existing account page for setup. Reads never
provision an Acorn. Service failure must not look like an unlinked account.

#### GET /wallet

~~~json
{"balance_sat": 12500, "read_at": "2026-12-14T15:04:05Z"}
~~~

Call `WalletService.balance` through the existing adapter. The current backend
loads wallet data with profile creation disabled. Measure its latency before
introducing polling or caching. The result is a cash reading, not a guarantee
that a future payment will settle. Exclude Clear assets and fiat estimates.
Use integer sats and UTC timestamps. `read_at` records when OakGate completed
the read, not when a relay last changed. Never substitute zero on failure.

#### GET /transactions?limit=5

~~~json
{
  "items": [
    {"kind":"debit","amount_sat":102,"fee_sat":2,"created_at":"2026-12-14T14:00:00Z"},
    {"kind":"credit","amount_sat":500,"fee_sat":0,"created_at":"2026-12-14T13:00:00Z"}
  ],
  "read_at": "2026-12-14T15:04:07Z"
}
~~~

Use `WalletService.transactions` and Acorn's `get_tx_history()` exclusively.
Never infer cash history from a local payment journal. Match the web display
in `app/transactions.py`. Map C, D and X to `credit`, `debit` and `failed`,
with `unknown` for unfamiliar types. Debit amounts include the fee exactly
once. The example shows 100 sats sent plus 2 sats in fees. Failed and unknown
rows are informational and must not be counted as settled movements.
Allow null for missing amounts, fees or dates. Sort undated rows last.
Omit comments, invoices, proofs, internal IDs and raw event content.

Apply the limit after sorting. An empty successful read returns `items: []`.
This bounded list makes no claim of complete history. The limit bounds the
response and may not reduce upstream work. No paging guarantee in the pilot.

After an active `/me` response, fetch balance and history independently.
A failed history read should leave a successful balance visible. The two
responses can reflect different moments. Discard late results after logout
or account changes. Never derive a balance by summing recent activity.

### Failures and operations

Use [Problem Details](https://www.rfc-editor.org/rfc/rfc9457.html) with
`application/problem+json`, a stable `code` and an opaque support reference.

~~~json
{"type":"about:blank","title":"Service Unavailable","status":503,
 "code":"wallet_unavailable","request_id":"req_example"}
~~~

| HTTP | Code | Client action |
| --- | --- | --- |
| 400 | `invalid_request` or `invalid_grant` | Correct input or restart the handoff |
| 401 | `invalid_session` | Clear session and sign in again |
| 403 | `insufficient_scope` | Stop and explain the missing permission |
| 409 | `wallet_inactive` | Refresh account state and show setup or support |
| 429 | `rate_limited` | Respect `Retry-After` |
| 503 | `session_unavailable` or `wallet_unavailable` | Preserve the distinction between failure and empty data |
| 504 | `wallet_timeout` | Offer a manual retry |

Return a Bearer challenge with 401. Normalize framework validation errors
to the contract. Bound concurrent reads per owner, rate-limit login and
exchange attempts, and measure per-route latency and timeout counts. Align
proxy and app timeouts with the wallet service's current 40-second read
limits. Avoid automatic polling. Redact query strings, credentials, callback
codes, personal data and financial payloads from proxy logs, application
logs, analytics and crash reports.

### Delivery and acceptance

1. **Contract first.** Add fixture-backed response models, OpenAPI examples
   and Android mock screens. Keep the router disabled by default per home.
2. **Identity pilot.** Register a development client and verify App Links on
   a real phone. Prove that browser and mobile resolve the same test owner.
   Reject mismatched state, redirect, issuer, verifier, replay and expired
   codes. Test concurrent redemption, cancellation and loss of app state.
3. **Wallet pilot.** Compare web and mobile results for the same test wallet.
   Cover zero balance, missing wallet, inactive binding, separate Clear
   balances, fees, failed transactions, ordering, limits and relay timeouts.
   Verify that a second account cannot see the first account's data.
4. **Release gate.** Test logout, expiry, operator revocation, unavailable
   Redis and late responses. Verify browser cookies and POS credentials
   cannot authorize mobile reads. Inspect logs and response schemas for
   secrets. Run `tests/test_acorn_boundary.py` and browser regression tests.
   Disable the router and revoke its sessions to roll back without changing
   custody, wallet data or browser sessions.

Before implementation, confirm the pilot home, Android package name, release
signing certificate fingerprint and verified return URL. Review the brokered
handoff against a dedicated Keycloak public client before committing to it.
A direct client is viable only after proving issuer/subject continuity,
audience restrictions and revocation behavior.

### Later capabilities

Design receiving, spending, records and NFC separately. A future payment API
needs an explicit review and approval step bound to the recipient, amount
and fee limit, owner-scoped idempotency keys, durable operation IDs and
status lookup after interruption. A timeout must never trigger a second
payment automatically. Keep recovery journals intact. Add distinct permissions
for records and payments. Never upgrade existing read-only sessions silently.
