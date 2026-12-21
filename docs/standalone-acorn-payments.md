---
title: Two wallets, one round trip
description: See how an OakGate user and someone running their own Acorn wallet exchanged Cash and Clear Brazil credits without sharing an account.
---

# Two wallets, one round trip

**Can I pay someone who doesn’t have an OakGate account?** Yes, if
they have a compatible wallet. In a live test, Cash and Clear Brazil
credits went from OakGate to a standalone Acorn wallet. Some of each
then travelled back to OakGate.

OakGate managed the keys for one wallet. The standalone Acorn kept
its keys under its owner’s control. Neither wallet needed access to
the other’s private keys.

## Going out · a public key

The Acorn user shared their **npub**, a public identifier for the wallet.
When the wallet was created, it also published a signed instruction
telling senders where to deliver payments. That place was **Spurline**,
a relay that carries encrypted messages.

The OakGate user could now send a payment without asking the other
person to register or create a username.

1. Open **Send**, choose Cash or a supported credit, and paste the
   recipient’s wallet npub into **Payment address**.
2. Enter the amount and choose **Review payment**. If OakGate asks
   where to look, select **Send directly to npub**.
3. Leave the relay blank to search the default, or enter the hostname
   the recipient gave you. OakGate adds `wss://` automatically.
4. Review again. Check the full npub, delivery relay, amount and fees
   before confirming.

Ask the recipient to confirm the npub and the type of credit they can
accept. The signed instruction tells OakGate where to deliver a payment.
It cannot tell you whether you copied the right person’s key.

## Coming back · a familiar address

For the return trip, the OakGate user shared their usual payment address.
It looks like an email address. Acorn used it to find the receiving
wallet and sent back **1 sat and 1 Clear Brazil credit**. The OakGate
user saw the payments in the app.

## Where did the balance go?

A sat is a small unit of bitcoin. Clear Brazil credits are separate
units issued by the Clear Brazil mint. The standalone wallet kept the
two balances separate throughout the test.

| Standalone Acorn wallet | Cash | Clear Brazil |
| --- | ---: | ---: |
| Arrived in the inbox | 4 sats | 3 credits |
| Available after acceptance | 3 sats | 3 credits |
| Left after paying back 1 of each | **0 sats** | **2 credits** |

The first Cash payment cost 1 sat to accept. On the way back, the
standalone wallet covered both sides’ fees, 1 sat each, so the
OakGate user could receive a full sat. No fee applied to the credits
in this test. Fees can make a big difference on small payments.

**A payment can arrive before it is available to spend.** The Acorn
user checked the inbox, accepted the payments and verified the new
balances before sending anything back.

[Read the live test record](078-standalone-acorn-payments.md) · [Explore Safebox-Acorn](https://trbouma.github.io/safebox-acorn/)
