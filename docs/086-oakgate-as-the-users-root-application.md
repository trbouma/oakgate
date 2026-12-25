# 086 — OakGate as the User’s Root Application

**Architecture brief · Acorn Connect pilot and product direction**

**OakGate is where a person manages how other applications use their Acorn.**
Taskwell is the first working example. A person can give Taskwell permission
to save a report, open it on another device and later withdraw access from
OakGate, even if they can no longer sign in to Taskwell.

[Follow a garden report from Taskwell to an Acorn](root-application.md)

## What “root” means

The [primary client role](021-mainstay-client-roles.md) describes where
people start. The root application role describes where they return when
they want to review a relationship, change their mind or recover control.

The term belongs to the user experience. It confers no administrator rights
over Taskwell, no authority over other people’s accounts and no requirement
for every Mainstay service to run inside OakGate. A useful test is whether
a person can answer three questions in one place. **Which app did I connect?
What did I allow? How do I stop it?**

## Separate applications, one explicit relationship

| Responsibility | Who handles it today |
| --- | --- |
| Sign-in | Keycloak authenticates the person to separate OakGate and Taskwell clients. Each app maintains its own session. |
| Wallet ownership | OakGate checks the verified issuer and subject against the active wallet binding. A matching email never establishes ownership. |
| Consent | OakGate registers the application, shows the request and keeps the authoritative grant and revocation history. |
| Application work | Taskwell manages its own account and experience. It derives a stable reference specific to that account and submits requests through Acorn Connect. |
| Record storage | Safebox-Acorn signs and encrypts the application collection. The home relay, such as Spurline, stores the encrypted snapshot. |
| Spending | The wallet holder controls Cash and Clear credits. Taskwell’s separate funded workflows can purchase inference through Clear402. The record grant has no financial authority. |

OakGate and Taskwell deploy independently. Their shared Keycloak realm
supports single sign-on, so a second sign-in may feel automatic. Pairing
still requires a separate decision. Taskwell can run its hosted simulation
without a wallet connection. Its **My Acorn** library depends on OakGate
being online to check the grant and reach the Acorn.

## Trace one decision

1. **Invite.** The holder opens **Preferences → Connected apps** in OakGate.
   A short-lived QR code identifies a single invitation. It contains no
   wallet key or spending token.
2. **Compare.** Taskwell requests access for its signed-in account. The
   holder compares the code and account reference, checks the registered
   origin and chooses a subset of permissions. Taskwell must finish pairing
   in the initiating session.
3. **Save.** The holder selects a completed report. OakGate checks the
   authenticated application, account, grant, operation and current wallet
   binding. Acorn saves the report in that account’s Taskwell collection.
   A storage retry must never repeat a paid assignment.
4. **Reopen.** A new session for the same account can reopen the report
   while the grant remains active. Changing the grant ID during a later
   pairing does not change the collection for the same Acorn, application
   and account.
5. **Stop.** Signing out ends a session. Revocation or expiry blocks future
   authorized access. Revocation cannot recall a download, reverse a
   completed write or erase the underlying records.

Taskwell can request read, create and update access to its preferences,
plus list, read and create access to completed reports. Listing exposes
report IDs only. Reports are immutable. The holder can approve fewer
operations. These permissions exclude personal records, other applications’
collections, wallet balances, key export and payments.

See [registration and consent](083-acorn-connect.md),
[QR pairing](084-acorn-connect-pairing.md) and
[record storage and recovery](085-acorn-connect-records.md).

## Funding would be a separate decision

Imagine Taskwell needs ten Inference Credits for a new assignment. A future
**Funding Requests** screen in OakGate could show the verified requester,
purpose, amount, issuing mint and expiry. The holder could decline it and
keep the existing report connection.

If approved, Acorn could issue a bearer token for the agreed amount.
Taskwell could collect it once, buy inference and retain change. The
wallet would need a durable request history and a way to reconcile uncertain
delivery without withdrawing twice. Once collected, a bearer token can be
spent independently. Revoking a record grant cannot call that value back.

This is a proposal. Requesting funds, receiving a recurring allowance and
spending directly against a wallet are different authorities. None follows
from an existing connection. The first candidate is explicit approval for
each allocation.

## Trust and continuity

In managed custody the OakGate operator holds Acorn keys. OakGate and
Taskwell can see the report text they process. Encryption protects the
collection on the relay. A user should understand both services’ roles
before sharing sensitive work.

The Acorn’s public identity can stay stable as access paths change. The
current grant is specific to OakGate’s issuing service and the registered
application. Moving an Acorn to another provider would also require verified
recovery, access to the records, preservation of the application account
mapping and fresh authorization where needed. Possession of an identifier
alone cannot transfer consent.

A compatible replacement root application remains a design goal. The
[Mainstay principles](010-mainstay-principles.md), the
[Go Independent design](004-go-independent.md) and Mainstay’s
[Invariant Identity and Dynamic Resolution specification](https://github.com/trbouma/mainstay/blob/main/docs/INVARIANT-IDENTITY-AND-DYNAMIC-RESOLUTION.md)
describe the continuity commitments behind that goal.
