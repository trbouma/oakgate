"""Disposable database, simulated NFC/checkout, local mint and relay fixtures only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import subprocess

from cryptography.fernet import Fernet
import pytest

from app import gift_decisions as decisions, postgres_migrations as pg
from app.custody import CustodyStore
from app.database import PostgresConnection
from app.gift_provisioning import GiftProvisioner
from app.gift_reservations import FundingWriter
from app.gift_settlement import advance_funding
from app.gift_storage import save_approval
from app.postgres_import import import_database
from app.wallets import WalletService
from trials.test_gift_settlement import approved_batch, balances, lab, CASH, RED, BLUE, RELAY
from trials.test_postgres_funding import cluster

CARD = b'OGG1' + bytes(96)
OTHER = b'OGG1' + bytes([1]) * 96


@pytest.fixture
def active(cluster, lab, tmp_path, monkeypatch):
    admin, runtime, funding, engine = cluster
    wallets, mints, journal = lab
    for mint in mints.values():
        mint.interrupt = False
    key = Fernet.generate_key()
    monkeypatch.setenv('OAKGATE_CUSTODY_KEY', key.decode())
    reopen, account, approval = asyncio.run(approved_batch(
        lab, tmp_path, (CASH, RED, BLUE), key=key, save=False))
    source = reopen()
    source.store.insert('b' * 64, wallets.material['holder'], 'active')
    import_database(source.store.path, tmp_path / 'snapshot', admin, writers_stopped=True)
    pg.upgrade_timed_gifts(admin, 'runtime')
    ident = approval.funding.provision_id
    subprocess.run(['psql', '-X', '-h', engine.url.query['host'], '-U', 'migrator',
                    '-d', 'isolated_gift_test', '-v', 'runtime=runtime', '-f',
                    str(Path(__file__).resolve().parents[1] / 'scripts/gift-nfc.sql')],
                   check=True, env={k: v for k, v in os.environ.items() if not k.startswith('PG')})
    with engine.begin() as db:
        origin, recipient = db.exec_driver_sql(
            "SELECT wallet_id FROM wallets WHERE status='active' ORDER BY owner").scalars().all()
        db.exec_driver_sql("""INSERT INTO gift_nfc.issuance
            (provision,origin_wallet,generation,encrypted_credential,fingerprint,issued_at,verified_at)
            VALUES(%s,%s,1,%s,%s,1,2)""", (ident, origin, b'trial', sha256(CARD).hexdigest()))
    store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
    service = GiftProvisioner(WalletService(store, wallets, default_relay=RELAY), [])
    service.limits = source.limits

    def run(action, *args, **kw):
        with closing(PostgresConnection(engine.connect())) as db, db:
            return action(service, db, ident, *args, **kw)

    # Only the isolated fixture owner can insert synthetic approvals.
    with monkeypatch.context() as patch:
        patch.setattr(store, 'connect', lambda: PostgresConnection(engine.connect()))
        with pytest.raises(ValueError, match='card mismatch'):
            save_approval(service, account, approval, card=OTHER)
        save_approval(service, account, approval, card=CARD)
    with pytest.raises(ValueError):
        run(decisions.activate, CARD)

    async def fund():
        with closing(FundingWriter(store, funding)) as writer:
            for _ in approval.funding.legs:
                await advance_funding(service, account, approval, verified_generation=1,
                                      journal=journal(), writer=writer, recover_only=False)
        assert await balances(wallets, 'gift') == {CASH: 5, RED: 8, BLUE: 8}

    try:
        asyncio.run(fund())
        with pytest.raises(ValueError):
            run(decisions.activate, OTHER)
        deadline = run(decisions.activate, CARD)
        yield run, origin, recipient, deadline
    finally:
        store.database.close()


def test_paid_across_expiry(active, monkeypatch, cluster):
    run, origin, recipient, deadline = active
    with pytest.raises(ValueError):
        run(decisions.reserve, OTHER, 'wrong', CASH, 1, fee_limit=0)
    run(decisions.reserve, CARD, 'first', CASH, 2, fee_limit=2)
    run(decisions.resolve, 'first', 'paid', actual_fee=1)
    run(decisions.reserve, CARD, 'second', RED, 3, fee_limit=0)
    monkeypatch.setattr(decisions, '_now', lambda db: deadline)
    with pytest.raises(ValueError):
        run(decisions.resolve, 'second', 'unknown', actual_fee=0)
    with pytest.raises(ValueError):
        run(decisions.decide)
    run(decisions.resolve, 'second', 'paid', actual_fee=0)
    with pytest.raises(ValueError):
        run(decisions.reserve, CARD, 'late', CASH, 1, fee_limit=0)
    with pytest.raises(ValueError):
        run(decisions.decide, claimant=recipient, raw=CARD)
    assert run(decisions.decide) == (('return', origin), {CASH: 2, RED: 5, BLUE: 8})
    with pytest.raises(ValueError):
        run(decisions.decide)
    with cluster[3].connect() as db:
        assert db.exec_driver_sql('SELECT accepted_at IS NOT NULL FROM gift_lifecycle').scalar_one()


def test_claim_wins_once(active, monkeypatch):
    run, _, recipient, deadline = active
    def claim(_):
        try:
            return run(decisions.decide, claimant=recipient, raw=CARD)
        except ValueError:
            return None
    with ThreadPoolExecutor(2) as pool:
        winners = list(pool.map(claim, range(2)))
    assert winners.count(None) == 1
    assert (('redeem', recipient), {CASH: 5, RED: 8, BLUE: 8}) in winners
    monkeypatch.setattr(decisions, '_now', lambda db: deadline + 1)
    with pytest.raises(ValueError):
        run(decisions.decide)
    with pytest.raises(ValueError):
        run(decisions.record_delivery, 'wrong', RED, net=8, fee=0, reference='redirect')
    run(decisions.record_delivery, recipient, RED, net=8, fee=0, reference='redeem-red')
    assert run(decisions.outstanding) == (('redeem', recipient), {CASH: 5, BLUE: 8})
    with pytest.raises(ValueError):
        run(decisions.decide)


def test_exhaustion_needs_inventory_and_settlement(active):
    run, _, _, _ = active
    for asset, n in [(CASH, 5), (RED, 8), (BLUE, 8)]:
        with pytest.raises(ValueError):
            run(decisions.exhaust, empty=True, settled=True)
        run(decisions.reserve, CARD, asset[0], asset, n, fee_limit=0)
        run(decisions.resolve, asset[0], 'paid', actual_fee=0)
    with pytest.raises(ValueError):
        run(decisions.exhaust, empty=True, settled=False)
    run(decisions.exhaust, empty=True, settled=True)
    with pytest.raises(ValueError):
        run(decisions.exhaust, empty=True, settled=True)


def test_local_merchant_and_return_with_lost_mint_reply(active, lab, monkeypatch):
    """A synthetic merchant transfer, not the POS HTTP or physical NFC path."""
    from acorn.acorn import AmbiguousSwapError
    from app.gift_funding import GiftFunding
    from app.gift_provisioning import asset_key

    wallets, mints, journal = lab
    run, origin, _, deadline = active

    async def exercise():
        gift, merchant = wallets.open('gift'), wallets.open('holder')
        item = dict(asset='clear', mint=RED[0], unit=RED[1], amount=3)
        intent = await GiftFunding.plan(dict(id='d' * 32, state='initialized', assets=[item]),
                                        gift, merchant, cash_mint=CASH[0], fee_limits={asset_key(item): 0})
        leg, = intent.legs
        def checkout(service, db, ident, raw):
            assert decisions.reserve_card(service, db, raw, leg.operation, RED, 3, fee_limit=0) == ident

        for invalid in (OTHER, b'not-a-gift', CARD[:-1]):
            with pytest.raises(ValueError):
                run(checkout, invalid)
        run(checkout, CARD)
        with pytest.raises(ValueError):
            run(checkout, CARD)
        await intent.submit(journal(), gift, merchant, leg)
        receipt = await intent.recover(journal(), gift, merchant, leg)
        assert receipt['state'] == 'confirmed' and receipt['recipient_amount'] == 3
        assert await balances(wallets, 'holder') == {RED: 3}
        run(decisions.resolve, leg.operation, 'paid', actual_fee=leg.quote.total_fee)
        monkeypatch.setattr(decisions, '_now', lambda db: deadline)
        destination, residual = run(decisions.decide)
        assert destination == ('return', origin)
        assert residual == await balances(wallets, 'gift') == {CASH: 5, RED: 5, BLUE: 8}

        # Cash sweep has four sats in fees in this local fixture.
        net = {CASH: 1, RED: 5, BLUE: 8}
        before = await balances(wallets, 'giver')
        plan = await wallets.plan('return', net, 4, journal=journal())
        for transfer in plan:
            mint = mints[transfer.leg.mint]
            mint.interrupt = True
            with pytest.raises(AmbiguousSwapError):
                await wallets.submit(journal(), transfer)
            result = await wallets.recover(journal(), transfer)
            assert result['state'] == 'confirmed'
            assert await wallets.recover(journal(), transfer) == result
            leg = transfer.leg
            asset = (leg.mint, leg.unit)
            receipt = dict(net=result['recipient_amount'], fee=leg.sender_fee + leg.receiver_fee,
                           reference=result['event_id'])
            with pytest.raises(ValueError):
                run(decisions.retire, empty=True, settled=True)
            run(decisions.record_delivery, origin, asset, **receipt)
            with pytest.raises(ValueError):
                run(decisions.record_delivery, origin, asset, **receipt)
            assert run(decisions.outstanding) == (destination, await balances(wallets, 'gift'))
        assert await balances(wallets, 'gift') == {}
        run(decisions.retire, empty=True, settled=True)
        with pytest.raises(ValueError):
            run(decisions.retire, empty=True, settled=True)
        assert await balances(wallets, 'giver') == {a: before[a] + net[a] for a in net}
        assert await balances(wallets, 'holder') == {RED: 3}

    asyncio.run(exercise())
