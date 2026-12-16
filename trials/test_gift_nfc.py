"""Wallet-session HTTP rehearsal on a disposable PostgreSQL cluster."""
import asyncio
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.fernet import Fernet

from app.config import AuthSettings
from app.custody import CustodyStore, identity_key
from app.main import create_app
from app.nfc_cards import card_header
from app.sessions import MemoryStore, record_key
from app.wallets import DEFAULT_RELAY, WalletService
from trials.test_postgres_funding import cluster

PATH = '/account/cards/gifts'
ORIGIN = 'https://oakgate.safebox.dev'
PLAN = [dict(asset='cash', amount=5), dict(asset='clear', mint='https://red.invalid', unit='credit', amount=8)]


@pytest.mark.parametrize('revision', [5, 6])
def test_inactive_issuance(cluster, tmp_path, monkeypatch, revision):
    from app import postgres_migrations as pg
    admin, runtime, _, engine = cluster
    if revision == 6:
        pg.upgrade_timed_gifts(admin, 'runtime')
    store = CustodyStore(tmp_path, Fernet.generate_key(), database_url=runtime, explicit_bindings=True)
    sessions = MemoryStore()
    backend = AsyncMock()
    backend.balance.return_value = 10
    backend.clear_balances.return_value = [dict(PLAN[1], keysets=[dict(keyset='x', amount=8)])]
    backend.prepare.return_value = {'relay': DEFAULT_RELAY, 'npub': 'new-gift'}
    backend.initialize.return_value = 0
    wallets = WalletService(store, backend)
    settings = AuthSettings(ORIGIN, client_secret='test')
    monkeypatch.setenv('OAKGATE_GIFT_PREPARATION', 'true')
    monkeypatch.setenv('OAKGATE_GIFT_LIMITS', json.dumps(PLAN))
    monkeypatch.delenv('OAKGATE_GIFT_NFC', raising=False)

    def application():
        return create_app(settings=settings, store=sessions, wallets=wallets)

    async def disabled():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(application()), base_url=ORIGIN) as client:
            assert (await client.get(PATH)).status_code == 404
            assert (await client.post(PATH + '/prepare')).status_code == 404
    monkeypatch.setenv('OAKGATE_ANDROID_PILOT_SHA256', ':'.join(['CD'] * 32))
    asyncio.run(disabled())
    monkeypatch.setenv('OAKGATE_GIFT_NFC', 'true')
    asyncio.run(disabled())
    subprocess.run(['psql', '-X', '-h', engine.url.query['host'], '-U', 'migrator',
                    '-d', 'isolated_gift_test', '-v', 'runtime=runtime', '-f',
                    str(Path(__file__).resolve().parents[1] / 'scripts/gift-nfc.sql')],
                   check=True, env={k: v for k, v in os.environ.items() if not k.startswith('PG')})
    monkeypatch.setenv('OAKGATE_GIFT_NFC', 'false')
    asyncio.run(disabled())
    monkeypatch.setenv('OAKGATE_GIFT_NFC', 'true')
    app = application()
    user = dict(iss='https://issuer.invalid', sub='giver', name='Giver')
    other = dict(user, sub='other')
    for person in (user, other):
        store.insert(identity_key(person), dict(npub=person['sub'], relay=DEFAULT_RELAY), 'active')

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN,
                                     headers={'origin': ORIGIN}) as client:
            async def login(token, person=user):
                await sessions.put(record_key('session', token), dict(
                    user=person, csrf='test', expires_at=time.time()+300), 300)
                client.cookies.clear()
                client.cookies.set('__Host-oakgate_session', token)

            async def post(action, **data):
                return await client.post(PATH + '/' + action, data={'csrf': 'test', **data})

            assert (await post('begin')).status_code == 401
            await login('one')
            page = await client.get(PATH)
            assert page.status_code == 200 and 'gift-nfc.js' in page.text
            assert 'no-store' in page.headers['cache-control']
            prepare = dict(request_key='prepare-an-unfunded-gift', assets=json.dumps(PLAN))
            result = await post('prepare', **prepare)
            assert result.status_code == 200, result.text
            ident = result.json()['id']
            assert (await post('prepare', **prepare)).json()['id'] == ident
            begin = dict(gift=ident, generation='0', purpose='write')
            assert (await post('begin', csrf='wrong', **begin)).status_code == 403
            client.headers['origin'] = 'https://pos.oakgate.safebox.dev'
            assert (await post('begin', **begin)).status_code == 403
            client.headers['origin'] = ORIGIN
            await login('other', other)
            assert (await post('begin', **begin)).status_code == 409
            await login('one')
            response = await post('begin', **begin)
            assert response.status_code == 200
            first = response.json()
            assert 'no-store' in response.headers['cache-control']
            assert base64.b64decode(first['payload']).startswith(b'OGG1')
            with pytest.raises(ValueError):
                card_header(first['payload'])
            assert (await post('begin', **begin)).status_code == 409
            finish = dict(gift=ident, purpose='write', **first)
            await login('two')
            assert (await post('finish', **finish)).status_code == 403
            await login('one')
            assert (await post('finish', **dict(finish, purpose='verify'))).status_code == 403
            assert (await post('finish', **dict(finish, payload='wrong'))).status_code == 409
            assert (await post('finish', **finish)).status_code == 409
            verify = dict(gift=ident, purpose='verify', generation='1')
            retry = (await post('begin', **verify)).json()
            assert retry['payload'] != first['payload'] and len(base64.b64decode(retry['payload'])) == 32
            with engine.begin() as db:
                db.exec_driver_sql('UPDATE gift_nfc.issuance SET expires=1')
            assert (await post('finish', gift=ident, purpose='verify', **retry)).status_code == 409
            retry = (await post('begin', **verify)).json()
            assert (await post('cancel', **verify, token=retry['token'])).status_code == 200
            assert (await post('finish', gift=ident, purpose='verify', **retry)).status_code == 409
            new = (await post('begin', **dict(verify, purpose='replace'))).json()
            assert new['payload'] != first['payload'] and new['generation'] == 2
            assert (await post('finish', **finish)).status_code == 409
            resumed = (await post('begin', gift=ident, purpose='verify', generation='2')).json()
            assert (await post('finish', gift=ident, purpose='replace', **new)).status_code == 403
            final = dict(gift=ident, purpose='verify', token=resumed['token'], generation=2, payload=new['payload'])
            assert (await post('finish', **final)).json() == {'state': 'verified_inactive'}
            assert (await post('finish', **final)).status_code == 409
            assert (await post('begin', **dict(verify, generation=2))).status_code == 409
            page = await client.get(PATH)
            assert 'Card verified' in page.text and new['payload'] not in page.text
            assert new['token'] not in page.text

    try:
        asyncio.run(run())
        if revision == 5:
            # Existing cards and credentials must survive the offline upgrade unchanged.
            def snapshot():
                with engine.connect() as conn:
                    return [conn.exec_driver_sql('SELECT * FROM ' + name + ' ORDER BY 1').all()
                            for name in ('wallets', 'wallet_bindings', 'bearer_provisions',
                                         'gift_nfc.issuance', 'nfc_cards')]
            before = snapshot()
            assert pg.upgrade_timed_gifts(admin, 'runtime') == {'personal': 2, 'bearer': 1}
            assert before == snapshot()
        with closing(store.connect()) as db:
            for table in ('gift_lifecycle', 'gift_transfers', 'gift_reservations', 'nfc_cards',
                          'nfc_pairings', 'bearer_issuances', 'bearer_funding'):
                assert db.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM wallets WHERE status='pending'").fetchone()[0] == 1
            assert db.execute('SELECT count(*) FROM wallet_bindings').fetchone()[0] == 2
    finally:
        store.database.close()
