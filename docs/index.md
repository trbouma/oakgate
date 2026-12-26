---
title: OakGate
description: More freedom in everyday life. Managed by default, with a path to independence.
hide:
  - toc
---

<section class="oakgate-hero" markdown>

<img class="oakgate-mark" src="assets/oakgate-logo.png" alt="OakGate oak tree and open gate">

<p class="oakgate-eyebrow">PART OF THE MAINSTAY FAMILY</p>

# OakGate

<p class="oakgate-tagline">More freedom in everyday life.</p>

[Read our Security Statement](security-statement.md)

<div class="oakgate-community-story" markdown>

<img class="oakgate-community-image" width="1536" height="1024" src="assets/oakgate-community-hero.png" alt="Leah stands confidently in a lively neighbourhood market, holding her phone and a grocery bag as neighbours exchange goods and help with a community event." fetchpriority="high">

## Connected to your community.

Leah stops at the market, pays for her groceries and greets a neighbour. Her community credits, everyday funds and membership records are close at hand and safe at home. A phone—or a paired card at a participating terminal—helps her get
on with her day.

OakGate brings these everyday exchanges into a familiar place: **Balances, Records
and Receipts**, with a trusted provider looking after the technical details.
Leah can focus on being part of her community.

[Meet Leah and discover OakGate](user-experiences/meet-project-oakgate.md){ .md-button .md-button--primary }

</div>

<p class="oakgate-intro">A custodial app built around safebox-acorn. Familiar sign-in, recovery kept close, and a path to independence when you choose.</p>

[Plan a deployment](planning-for-oakgate.md){ .md-button .md-button--primary }
[Explore the direction](product-direction.md){ .md-button }

</section>

!!! note "Early development"
    OakGate supports sign-in, Acorn custody, Everyday Funds, Community Credits, records, wallet messages and POS workflows. Features have been exercised on the existing deployment; every new instance still needs configuration and acceptance checks. See [project status](project-status.md) for confirmed results and remaining work. The complete Go Independent workflow remains planned.

## Managed by default. Independent by choice.

OakGate lets people use their safebox without managing keys and relay settings in everyday life. It retains encrypted wallet secrets and recovery material, and provides recovery disclosure after fresh authentication. Independent restoration still needs verification; disclosing recovery material does not end custody.

<div class="oakgate-grid" markdown>

<article class="oakgate-card" markdown>

### A familiar entrance

Sign in through Keycloak using the options your provider enables: Google, email and password, or an enrolled NFC card. Google is optional and replaceable.

[Authentication design →](001-authentication-design.md)

</article>

<article class="oakgate-card" markdown>

### Recovery kept close

Retain the keys, recovery phrase, bootstrap relay, and additional information needed to recover the same safebox independently.

[The custodial model →](product-direction.md)

</article>

<article class="oakgate-card" markdown>

### Go Independent

The planned workflow will help you recover your safebox outside OakGate, end the relationship and request deletion of the information OakGate holds about you. Recovery disclosure is available now; the complete departure workflow is not.

[Read the design note →](004-go-independent.md)

</article>

</div>

<section class="oakgate-independence" markdown>

## Take it from here.

**Go Independent** is a design commitment: prepare the user to operate on their own before ending custody. The safebox remains intact. OakGate must explain what it deletes, what may remain temporarily, and why deletion cannot be independently proven.

[Understand Go Independent](004-go-independent.md){ .md-button }

</section>

## User Experiences

Meet Project OakGate, the custodial version of Safebox, then see how it fits
into everyday life: a wallet holder pairs a card and pays
with a tap, while a small merchant equips several counters to receive Everyday Funds and
Community Credits into one wallet. The same terminals can now request and display `whoami`,
`myinfo`, `emergency`, `health`, `benefits`, `member` and `pass` records, including
category descendants. QR wallet approval and NFC support participating
remote homes.

[Meet Project OakGate](user-experiences/meet-project-oakgate.md){ .md-button .md-button--primary }
[From a wallet to a card](user-experiences/card-pairing-and-payments.md){ .md-button }
[One wallet, several counters](user-experiences/one-wallet-several-counters.md){ .md-button }
[A city-backed food network](user-experiences/food-hamper-network.md){ .md-button }
[Explore User Experiences](user-experiences/index.md){ .md-button }

## Independent homes. One connected experience.

[![A wallet, card and merchant POS connect across two independent OakGate homes, with private keys retained at the issuing home.](assets/user-experiences/connected-homes.png)](user-experiences/connected-homes.md){ .oakgate-experience-image }

Your app, card and a participating merchant's POS can work together even when
operated by different OakGate homes. Signed requests connect payments, balance
lookups and record presentations while each home retains its own users and custody.
Acceptance policies and online connectivity apply; live deployment checks remain required.

[Explore the connected experience](user-experiences/connected-homes.md){ .md-button .md-button--primary }
[How the homes work together](039-cross-home-pos.md){ .md-button }

## One family, different responsibilities

OakGate adds a managed experience around Acorn's capabilities. Safebox Web represents the approach where the application does not retain the user's `nsec`; OakGate intentionally takes on that custody. These are different choices about responsibility, not interchangeable interfaces.

<div class="oakgate-family" markdown>

[**Mainstay** — the product family](https://trbouma.github.io/mainstay/)

[**Acorn** — safebox capabilities](https://trbouma.github.io/safebox-acorn/)

[**Safebox Web** — a different custody model](https://trbouma.github.io/safebox-web/)

</div>

## Your wallet and the apps you connect

Can you let an app save a report without letting it spend your credits?
[Follow Leah from laptop to phone](root-application.md) as she connects
Taskwell, chooses what it can access and learns how to turn that access off.

## Every wallet is a point of sale

You’ve fixed a flat tyre. The rider owes you five credits. [See how to
take payment on your phone](personal-point-of-sale.md) and when to set
up a separate till for volunteers.

## Two wallets, one round trip

One person uses OakGate. The other manages their own Acorn wallet.
[Follow Cash and Clear Brazil credits in both directions](standalone-acorn-payments.md)
and see why the two people could pay each other without joining the same service.

## One card, two ways to pay

Tap a gift card at a shop to spend Cash or community credits. Tap it
against a friend’s phone to receive more. [Follow Sam’s card through both taps](two-way-payments.md)
and see what happens to the balance at expiry.

## Gifted funds or a gift wallet?

Today’s gift card opens a separate wallet with funds. What if the card
itself held the credits? [Follow a proposed Funded Card purchase](funded-cards.md)
and see how a shop could take 15 credits and write 85 back as change.

## Could I pay by Bluetooth?

[Visit a market stall in this proposed checkout](direct-bluetooth-payments.md)
and see how a phone could hand Cash or Clear credits directly to a nearby till.

## Start with what works today

[Do I need an app to use OakGate?](using-oakgate.md)

Using Android? [Find the signed wallet and POS apps and learn how OakGate releases work](releases.md).

Run the FastAPI app locally with Poetry, or deploy its container alongside Keycloak on your own server. Containers are built on the deployment machine.

[Local development](003-fastapi-app.md){ .md-button }
[Deployment guide](002-keycloak-beelink.md){ .md-button }
[Project status](project-status.md){ .md-button }
