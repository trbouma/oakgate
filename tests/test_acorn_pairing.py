"""Run only on a disposable Phase 3 database. Optionally mount the Taskwell test client."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import re
import secrets
import sys
from types import SimpleNamespace

import httpx
import pytest

from app import acorn_connect as grants, acorn_pairing as pairing
from app.acorn_connect_admin import register
from app.acorn_connect_routes import PATH
from app.database import PostgresConnection
from test_acorn_connect import pilot, ORIGIN

API = '/api/acorn-connect/v1/taskwell'


@pytest.fixture
def pair(monkeypatch, request):
    monkeypatch.setenv('OAKGATE_ACORN_PAIRING', 'true')
    service, args, _, client, _, admin = request.getfixturevalue('pilot')
    if not service.pairing:
        pytest.skip('Requires scripts/acorn-pairing.sql')
    # Each test gets its own synthetic registry entry.
    app = 'pilot' + secrets.token_hex(8)
    origin = f'https://{app}.example'
    monkeypatch.setattr(pairing, 'APP', app)
    monkeypatch.setattr(pairing, 'ORIGIN', origin)
    secret = secrets.token_hex(32)
    with closing(PostgresConnection(admin.connect())) as db, db:
        register(db, app, 'Taskwell', origin, secret, grants.PERMISSIONS)
    return service, client, args['owner'], secret


async def invite(client):
    reply = await client.post(PATH + '/invite', headers={'Origin': ORIGIN}, data={'csrf':'csrf-test'})
    assert reply.status_code == 200 and '<svg' in reply.text
    assert 'no-store' in reply.headers['cache-control']
    return re.search(r'acorn-connect:1:https://oakgate.example:([a-f0-9]{64})', reply.text)[1]


def test_atomic_reservation_and_receipt(pair):
    service, client, owner, secret = pair
    headers = {'Authorization':'Bearer '+secret, 'Origin':pairing.ORIGIN}
    identity = dict(account=secrets.token_hex(32), session=secrets.token_hex(32))

    async def run():
        async with client:
            assert (await client.post(PATH+'/invite', data={'csrf':'csrf-test'})).status_code == 403
            async def call(**kw):
                return await client.post(API, headers=headers, json={**identity, **kw})
            old = await invite(client)
            token = await invite(client)
            scan = dict(action='scan', days=7, token=token)
            assert (await call(action='scan', days=1, token=old)).status_code == 403
            assert (await call(**scan, owner=owner)).status_code == 403
            assert (await client.post(API, json=scan)).status_code == 403
            a,b = await asyncio.gather(call(**scan), call(**scan, account=secrets.token_hex(32)))
            assert sorted([a.status_code, b.status_code]) == [200,403]
            handle = (a if a.status_code == 200 else b).json()['id']
            row = service.overview(owner)[0]
            identity['account'] = row['account_ref']
            assert row['id'] == handle
            assert (await call(action='finish', id=handle)).status_code == 403
            service.decide(owner, handle, 'approve', ['report.read'])
            auth = dict(app_id=pairing.APP, origin=pairing.ORIGIN, secret=secret, handle=handle,
                        permission='report.read', account_ref=identity['account'])
            with pytest.raises(grants.Refused):
                service.authorize(**auth)
            assert (await call(action='finish', id=handle, session='0'*64)).status_code == 403
            assert (await call(action='finish', id=handle, account='f'*64)).status_code == 403
            a,b = await asyncio.gather(*(call(action='finish', id=handle) for _ in range(2)))
            assert sorted([a.status_code,b.status_code]) == [200,403]
            assert service.authorize(**auth).app_id == pairing.APP
            assert (await call(action='status', session='f'*64)).json()['allowed'] == ['report.read']
            assert (await call(action='disconnect', id=handle)).status_code == 200
            assert (await call(**scan)).status_code == 403
            with pytest.raises(grants.Refused):
                service.authorize(**auth)
    asyncio.run(run())


def test_expired_and_denied_pairings(pair, monkeypatch):
    service, client, owner, secret = pair
    now = 1000
    for module in (grants, pairing):
        monkeypatch.setattr(module, 'time', SimpleNamespace(time=lambda: now))
    def scan(token):
        return pairing.exchange(service, dict(action='scan', days=1, token=token,
            account='a'*64, session='b'*64), secret)['id']
    def new():
        return pairing.issue(service, owner)[0].split(':')[-1]
    token = new()
    now += 300
    with pytest.raises(grants.Refused):
        scan(token)
    handle = scan(new())
    service.decide(owner, handle, 'deny')
    handle = scan(new())
    service.decide(owner, handle, 'approve', ['preferences.read'])
    now += 301
    assert {row['id']: row['status'] for row in service.overview(owner)}[handle] == 'Expired'
    with pytest.raises(grants.Refused):
        pairing.exchange(service, dict(action='finish', id=handle, account='a'*64, session='b'*64), secret)
    assert scan(new()) != handle


@pytest.mark.skipif(not os.getenv('TASKWELL_HOSTED_TEST_DIR'), reason='Optional cross-repository test')
def test_taskwell_and_oakgate(pair, monkeypatch):
    service, client, owner, secret = pair
    hosted = Path(os.environ['TASKWELL_HOSTED_TEST_DIR'])
    monkeypatch.syspath_prepend(str(hosted))
    # Use the hosted test environment's extra packages, preserving OakGate's FastAPI.
    monkeypatch.setattr(sys, 'path', sys.path + [str(next((hosted/'.venv/lib').glob('python*/site-packages')))])
    import server
    import pairing as consumer
    monkeypatch.setenv('TASKWELL_ACORN_PAIRING','true')
    monkeypatch.setenv('TASKWELL_ACORN_SECRET',secret)
    monkeypatch.setenv('TASKWELL_ACORN_BINDING_KEY',secrets.token_hex(32))
    # Use the synthetic registration instead of the public app identity.
    monkeypatch.setattr(server, 'SITE', pairing.ORIGIN)
    monkeypatch.setattr(consumer, 'PREFIX', 'acorn-connect:1:'+ORIGIN+':')
    monkeypatch.setattr(consumer, 'httpx', SimpleNamespace(HTTPError=httpx.HTTPError,
        AsyncClient=lambda **kw: httpx.AsyncClient(transport=client._transport, **kw)))
    sid = server.random_id()
    cache = {server.key('session',sid):json.dumps(dict(iss=server.ISSUER,sub='demo',csrf='test'))}
    task = server.create_app(cache, 'test')
    async def run():
        async with client, httpx.AsyncClient(transport=httpx.ASGITransport(app=task),
                                               base_url='https://taskwell.safebox.dev') as tw:
            tw.cookies.set(server.SESSION, sid)
            async def post(**form):
                return await tw.post(consumer.PATH,headers={'Origin':server.SITE},data=dict(csrf='test',**form))
            token = await invite(client)
            assert (await post(action='scan', invitation=consumer.PREFIX+token, days='7')).status_code == 303
            pending = (await tw.get(consumer.PATH)).text
            row = service.overview(owner)[0]
            wallet = (await client.get(PATH)).text
            assert all(value in pending and value in wallet for value in (row['code'],row['account_ref']))
            assert secret not in pending and token not in pending
            response = await client.post(PATH,headers={'Origin':ORIGIN},data=dict(
                csrf='csrf-test', id=row['id'],action='approve',permission='report.read'))
            assert response.status_code == 303
            assert 'Finish pairing' in (await tw.get(consumer.PATH)).text
            assert (await post(action='finish',id=row['id'])).status_code == 303
            assert 'Disconnect Acorn' in (await tw.get(consumer.PATH)).text
            service.decide(owner,row['id'],'revoke')
            assert 'Pair with OakGate' in (await tw.get(consumer.PATH)).text
    asyncio.run(run())
