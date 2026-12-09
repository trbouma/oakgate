# Passkey sign-in with Keycloak

Design note — 5 December 2026 | Proposed; not deployed

## Decision

Add an optional **Sign in with a passkey** path to OakGate's normal Keycloak
login. Keycloak is the WebAuthn relying party and continues to issue OIDC
tokens. OakGate keeps its existing authorization-code flow with PKCE, callback,
session, and wallet lookup. Keep Google and email/password sign-in available.
Do not change the separate NFC login client.

This is a way for an existing user to sign in without relying on Google for
that login. It does not make the hosted wallet independent of Keycloak or
change the custody model. See [Keycloak operations](028-keycloak-operations.md)
and [session authentication and wallet custody](044-session-authentication-and-wallet-custody.md).

## Enroll and sign in

1. **Enroll while signed in to the existing account.** Start with a test user
   already linked to a test wallet. Enable **WebAuthn Register Passwordless**
   in the realm and assign it only to that user for the pilot. Authenticate by
   the existing Google or email/password path, then register the passkey on
   the Keycloak page. Later, an opt-in **Add a passkey** button in OakGate
   preferences can start a normal OIDC authorization request with
   `kc_action=webauthn-register-passwordless`. For an in-app enrollment route,
   require fresh authentication, bind the request to the current OakGate
   session, and verify that the callback returns the same issuer and subject.
   Do not use an email match to link accounts. Treat a cancelled enrollment
   as a cancellation, not a successful setup.
2. **Sign in to Keycloak directly.** Keycloak generates a fresh WebAuthn
   challenge. The user's passkey provider signs the response after local
   approval; Keycloak checks the assertion against the registered public key.
   The browser then returns to OakGate's existing OIDC callback. The passkey
   and WebAuthn assertion stay out of OakGate's application layer. This is
   distinct from using a Google passkey upstream and then returning through
   the Google broker.
3. **Resolve the same wallet.** All three normal sign-in paths must yield the
   same validated `(iss, sub)` for an enrolled user and resolve the same Acorn
   wallet. The Keycloak credential ID, email address and Google identity are
   not wallet identifiers. Do not provision a second realm user or wallet
   during enrollment. A second enrollment can add a separate credential, but
   syncing a passkey does not create a second registered credential.

## Keycloak configuration and boundaries

- The repository pins Keycloak **26.8.1**; confirm the version and browser flow
  actually deployed before enabling anything. In an isolated test realm or
  staging deployment, enable **Passkeys** under **Authentication → Policies →
  WebAuthn Passwordless Policy**. Use discoverable credentials and require
  user verification. Verify that the standard sign-in form or active theme
  exposes a passkey button; browser autofill is optional. Keep registration
  opt-in, not a realm-wide default required action.
- Use the Keycloak login hostname as the WebAuthn relying party ID. For the
  documented deployment the proposed RP ID is `keycloak.safebox.dev` and the
  browser origin is `https://keycloak.safebox.dev`. Do not use the OakGate app
  hostname, a URL with a path, or the parent domain by default. Use an
  appropriate separate RP ID for a separate staging hostname. Changing the
  production RP ID later can require re-enrollment. Do not change the OIDC
  issuer or subject mapping as part of this work.
- Keycloak stores the public credential. The device's passkey manager holds
  the private credential, which may sync across devices belonging to that
  manager. This is not necessarily proof of a particular physical device.
  No passkey material is used to derive, unwrap or operate an Acorn key.
- A passkey signs the user in. It does not sign a payment, replace OakGate's
  wallet or card PIN, change any existing action-specific reauthentication
  requirement, or replace independent Acorn recovery. Check sensitive existing
  flows explicitly before rolling out passkeys to `oakgate-web`. Using a PIN
  or biometrics to approve a WebAuthn assertion does not by itself satisfy any
  separate OakGate policy for authorizing an action.
- Removing a registered credential in Keycloak blocks future sign-ins with
  that credential. It does not erase a saved copy from a user's device, revoke
  their other credentials, or immediately terminate existing OakGate sessions.
  Keep the current recovery options and document the separate session response
  for a lost device. Passkey sign-in does not make a session immune to theft,
  and fallback methods retain their own security properties.

## Pilot acceptance and rollback

- Record the test user's issuer, subject and wallet public identifier before
  enrollment. In fresh browser sessions, exercise passkey, Google and
  email/password (for methods already linked to that user). Confirm exactly
  the same account and wallet, with no duplicate provisioning.
- Check the explicit passkey button on a modern desktop browser and on
  iPhone Safari. Cancel enrollment and cancel sign-in; neither should leave
  the user locked out. Test Keycloak credential removal in a new browser
  session, then verify the existing fallback still works. Test separately
  what happens to an already active OakGate session.
- Verify normal logout and the existing fresh-auth path for sensitive settings,
  payment approval rules, and the separate NFC login path. Do not use a real
  wallet, funds, or customer record for the pilot.
- If the pilot fails, remove the pilot enrollment action and revert the
  passkey login configuration in the test environment. Preserve existing
  user IDs, wallet mappings and alternative sign-in paths. No production
  changes are part of this note.

References: [Keycloak passkey support](https://www.keycloak.org/2025/09/passkeys-support-26-4),
[Keycloak Server Administration Guide](https://www.keycloak.org/docs/latest/server_admin/index.html),
and [W3C WebAuthn](https://www.w3.org/TR/webauthn-3/).
