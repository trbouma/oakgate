"""Real HTTP routes, installed Acorn, simulated card, local mints and disposable SQL."""
import asyncio
import base64
from hashlib import sha256
import json
import os
import subprocess
import time
from unittest.mock import AsyncMock

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
import pytest

from app import postgres_migrations as pg
from app.config import AuthSettings
from app.custody import CustodyStore, identity_key
from app.main import create_app
from app.postgres_import import import_database
from app.sessions import MemoryStore, record_key
from app.wallets import WalletService
from trials.gift_checkout import exercise_checkout
from trials.test_gift_nfc import ORIGIN, PATH
from trials.test_gift_settlement import approved_batch, balances, lab, CASH, RED, BLUE, RELAY
from trials.test_postgres_funding import cluster


@pytest.mark.parametrize('assets,days,interrupt', [((CASH,), 7, False), ((RED,), 90, False),
                                                   ((CASH, RED), 30, False),
                                                   ((CASH, RED, BLUE), 30, True)])
def test_activate(cluster, lab, tmp_path, monkeypatch, assets, days, interrupt):
    admin, runtime, worker, engine = cluster
    wallets, mints, journal = lab
    user = dict(iss='https://issuer.invalid', sub='giver', name='Giver')
    key = Fernet.generate_key()
    monkeypatch.setenv('OAKGATE_CUSTODY_KEY', key.decode())
    for mint in mints.values():
        mint.interrupt = False
    source, account, approval = asyncio.run(approved_batch(
        lab, tmp_path, assets, key=key, save=False, account=identity_key(user)))
    # Production reopens the donor for submission, without the quote's proof cache.
    open_wallet = wallets.wallet
    def cold_wallet(material):
        wallet = open_wallet(material)
        if material == wallets.material['giver']:
            wallet.known_mints = {}
            wallet.proofs = []
        return wallet
    monkeypatch.setattr(wallets, 'wallet', cold_wallet)
    import_database(source().store.path, tmp_path / 'snapshot', admin, writers_stopped=True)
    pg.upgrade_timed_gifts(admin, 'runtime')
    ident = approval.funding.provision_id
    def sql(user, *args):
        subprocess.run(['psql', '-X', '-h', engine.url.query['host'], '-U', user,
                        '-d', 'isolated_gift_test', '-v', 'ON_ERROR_STOP=1', *args],
                       check=True, env={k: v for k, v in os.environ.items() if not k.startswith('PG')})
    sql('bootstrap', '-c', 'CREATE ROLE approval LOGIN')
    sql('migrator', '-v', 'runtime=runtime', '-f', 'scripts/gift-nfc.sql')
    sql('migrator', '-v', 'approval=approval', '-v', 'worker=funding', '-f', 'scripts/gift-activation.sql')
    raw = b'OGG1' + os.urandom(96)
    with engine.begin() as db:
        db.exec_driver_sql("""INSERT INTO gift_nfc.issuance
            (provision,origin_wallet,generation,encrypted_credential,fingerprint,issued_at,verified_at)
            SELECT %s,wallet_id,1,%s,%s,1,2 FROM wallets WHERE status='active'""",
            (ident, b'trial', sha256(raw).hexdigest()))
    store = CustodyStore(tmp_path, key, database_url=runtime, explicit_bindings=True)
    sessions = MemoryStore()
    monkeypatch.setenv('OAKGATE_POS_ENABLED', 'true')
    monkeypatch.delenv('OAKGATE_GIFT_POS', raising=False)
    donor = dict(user, sub='contributor')
    credit_test = assets == (CASH, RED)
    store.insert(identity_key(donor) if credit_test else 'b' * 64, wallets.material['holder'], 'active')
    sql('bootstrap', '-c', 'CREATE ROLE checkout LOGIN')
    sql('migrator', '-v', 'gift_pos=checkout', '-f', 'scripts/gift-pos.sql')
    limits = [dict(asset='cash', amount=100)] + [
        dict(asset='clear', mint=a[0], unit=a[1], amount=10) for a in (RED, BLUE)]
    for name, value in dict(PREPARATION='true', NFC='true', LIMITS=json.dumps(limits),
                            CASH_FEE_CAP='5', CLEAR_FEE_CAP='5', WORKER_URL=worker,
                            APPROVAL_URL=worker.replace('funding@', 'approval@'),
                            JOURNAL=str(journal.path), JOURNAL_KEY=journal.key.decode()).items():
        monkeypatch.setenv('OAKGATE_GIFT_' + name, value)
    monkeypatch.setenv('OAKGATE_ANDROID_PILOT_SHA256', ':'.join(['CD'] * 32))
    def application():
        return create_app(settings=AuthSettings(ORIGIN, client_secret='test'), store=sessions,
                          wallets=WalletService(store, wallets, default_relay=RELAY))

    async def run():
        monkeypatch.delenv('OAKGATE_GIFT_FUNDING', raising=False)
        assert not application().state.gift_funding_enabled
        monkeypatch.setenv('OAKGATE_GIFT_FUNDING', 'true')
        with monkeypatch.context() as patch:
            patch.setenv('OAKGATE_GIFT_APPROVAL_URL', admin)
            assert not application().state.gift_funding_enabled
            patch.setenv('OAKGATE_GIFT_JOURNAL', str(tmp_path / 'missing'))
            patch.setenv('OAKGATE_GIFT_APPROVAL_URL', worker.replace('funding@', 'approval@'))
            assert not application().state.gift_funding_enabled
        app = application()
        assert app.state.gift_funding_enabled
        assert not app.state.gift_pos_enabled
        async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN,
                               headers={'origin': ORIGIN}) as client:
            for sid in ('one', 'two'):
                await sessions.put(record_key('session', sid), dict(
                    user=user, csrf='test', expires_at=time.time()+300), 300)
            fields = dict(csrf='test', gift=ident, generation='1', purpose='fund', days=str(days))
            async def post(action, **params):
                return await client.post(PATH + '/' + action, data={**fields, **params})
            async def review():
                result = await post('review')
                assert result.status_code == 200, result.text
                body = result.json()
                assert base64.b64decode(body['payload']) == sha256(raw).digest()
                assert len(body['lines']) == len(assets)
                return dict(token=body['token'], payload=base64.b64encode(raw).decode())
            assert (await post('review')).status_code == 401
            client.cookies.set('__Host-oakgate_session', 'one')
            assert 'Fund &amp; activate' in (await client.get(PATH)).text
            assert (await post('review', csrf='bad')).status_code == 403
            assert (await post('review', days='0')).status_code == 400
            assert (await post('review', generation='2')).status_code == 409
            attempt = await review()
            client.cookies.set('__Host-oakgate_session', 'two')
            assert (await post('fund', **attempt)).status_code == 409
            client.cookies.set('__Host-oakgate_session', 'one')
            assert (await post('fund', **attempt, days='90' if days != 90 else '7')).status_code == 409
            wrong = base64.b64encode(b'OGG1' + bytes(96)).decode()
            assert (await post('fund', **dict(attempt, payload=wrong))).status_code == 409
            assert (await post('fund', **attempt)).status_code == 409
            with engine.connect() as db:
                assert not db.exec_driver_sql('SELECT count(*) FROM gift_lifecycle').scalar_one()
            attempt = await review()
            if interrupt:
                mints[RED[0]].interrupt = True
                assert (await post('fund', **attempt)).status_code == 409
                with engine.connect() as db:
                    assert db.exec_driver_sql('SELECT activated_at FROM gift_lifecycle').scalar_one() is None
                assert 'Review &amp; resume' in (await client.get(PATH)).text
                with monkeypatch.context() as patch:
                    await exercise_checkout(application, patch, assets, lab, engine, worker, raw, inactive=True)
                mints[RED[0]].interrupt = False
                attempt = await review()
            if assets == (CASH,):
                with monkeypatch.context() as patch:
                    patch.setattr(wallets, 'balance', AsyncMock(return_value=0))
                    assert (await post('fund', **attempt)).status_code == 409
                with engine.connect() as db:
                    assert db.exec_driver_sql('SELECT activated_at FROM gift_lifecycle').scalar_one() is None
                attempt = await review()
            result = await post('fund', **attempt)
            assert result.status_code == 200, result.text
            assert result.json()['state'] == 'active'
            assert (await post('fund', **attempt)).status_code == 409
            assert (await post('review')).status_code == 409
            assert 'data-deadline' in (await client.get(PATH)).text
            with engine.connect() as db:
                assert db.exec_driver_sql('SELECT deadline-activated_at FROM gift_lifecycle').scalar_one() == days*86400
            assert await balances(wallets, 'gift') == {a: 5 if a == CASH else 8 for a in assets}
            if credit_test:
                import re
                from contextlib import closing
                from app import gift_decisions
                from app.clear_balances import asset_id
                from app.gift_credit import _writer, reconcile
                from app.custody import Busy
                monkeypatch.setenv('OAKGATE_GIFT_POS', 'true')
                monkeypatch.setenv('OAKGATE_GIFT_POS_CASH_FEE_CAP', '4')
                monkeypatch.setenv('OAKGATE_GIFT_POS_CLEAR_FEE_CAP', '4')
                monkeypatch.setenv('OAKGATE_GIFT_POS_URL', worker.replace('funding@', 'checkout@'))
                app = application()
                assert app.state.gift_pos_enabled
                await sessions.put(record_key('session', 'three'), dict(
                    user=donor, csrf='test', expires_at=time.time()+300), 300)
                sender = wallets.open('holder')
                # LocalMint.seed derives its disposable secret from the unit.
                # Give the contributor a different proof from the original giver.
                def contributor_proof(mint):
                    with monkeypatch.context() as patch:
                        patch.setattr(mint, 'unit', 'contributor-' + mint.unit)
                        return mint.seed()
                await sender.add_proofs_obj([contributor_proof(mints[CASH[0]])])
                await sender.add_clear_proof_event(mint=RED[0], unit=RED[1], proofs=[contributor_proof(mints[RED[0]])])
                red = asset_id(*RED)
                app.state.send.clear_assets = AsyncMock(return_value=[dict(id=red, mint=RED[0],
                    unit=RED[1], display_name='Community', display_unit='credits', amount=16)])
                service = app.state.gift_provisioning
                async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN,
                        headers={'origin': ORIGIN}) as payer:
                    payer.cookies.set('__Host-oakgate_session', 'three')
                    fields = dict(csrf='test', amount='2', card_payload=base64.b64encode(raw).decode())
                    path = '/account/send'
                    assert (await payer.post(path, data=fields)).status_code == 400
                    monkeypatch.setenv('OAKGATE_GIFT_RECEIVE', 'true')
                    assert (await payer.post(path, data=dict(fields, card_payload=wrong))).status_code == 400
                    over = await payer.post(path, data=dict(fields, amount='96'))
                    assert over.status_code == 400 and 'limit of 100 sats' in over.text
                    over = await payer.post(path, data=dict(fields, asset=red, amount='3'))
                    assert over.status_code == 400 and 'limit of 10 credits' in over.text
                    from app import gift_credit
                    with monkeypatch.context() as expired:
                        expired.setattr(gift_credit, '_now', lambda db: result.json()['deadline'])
                        closed = await payer.post(path, data=fields)
                        assert closed.status_code == 400 and 'gift has expired' in closed.text
                    for asset in ('', red):
                        response = await payer.post(path, data=dict(fields, asset=asset))
                        assert response.status_code == 200, response.text
                        assert 'original giver' in response.text and 'UTC' in response.text
                        token = re.search('name="token" value="([^"]+)"', response.text)[1]
                        data = dict(csrf='test', token=token, terms='accepted')
                        assert (await client.post(path+'/gift', data=data)).status_code == 409
                        assert (await payer.post(path+'/gift', data=dict(data, terms=''))).status_code == 409
                        if asset:
                            mints[RED[0]].interrupt = True
                        result = await payer.post(path+'/gift', data=data)
                        if not asset:
                            assert 'Payment confirmed' in result.text, result.text
                        else:
                            assert result.status_code == 409
                            with pytest.raises(Busy):
                                store.acquire(identity_key(donor))
                            with engine.connect() as db:
                                op = db.exec_driver_sql('SELECT payment_id FROM gift_reservations WHERE outcome IS NULL').scalar_one()
                            from app.gift_provisioning import GiftProvisioner
                            await reconcile(GiftProvisioner(service.wallets, []), op)
                            with pytest.raises(ValueError):
                                await reconcile(service, op)
                        assert (await payer.post(path+'/gift', data=data)).status_code == 409
                    assert await balances(wallets, 'gift') == {CASH: 7, RED: 10}
                    store.release(identity_key(donor), store.acquire(identity_key(donor)))
                    with closing(_writer(service)) as writer, closing(writer.connect()) as db, db:
                        row, gift = gift_decisions._load(service, db, ident)
                        assert gift.balances == {CASH: 7, RED: 10} and not gift.accepted
                        assert gift.deadline == row['activated_at'] + days*86400
                        # Simulate a verified checkout for more than the original Cash balance.
                        assert gift_decisions.reserve_card(service, db, raw, 'sale', CASH, 6, fee_limit=0) == ident
                        gift_decisions.resolve(service, db, ident, 'sale', 'paid', actual_fee=0)
                        _, gift = gift_decisions._load(service, db, ident)
                        assert gift.accepted and gift.decide(gift.deadline)
                        assert gift.disposition == ('return', row['origin_wallet'])
                        assert gift.balances == {CASH: 1, RED: 10}
                return
            await exercise_checkout(application, monkeypatch, assets, lab, engine, worker, raw)
    try:
        asyncio.run(run())
    finally:
        store.database.close()
