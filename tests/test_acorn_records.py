"""Disposable PostgreSQL plus real Acorn with an in-memory home relay."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
from types import SimpleNamespace

import httpx
import pytest
from acorn import acorn as runtime

from app import acorn_connect as grants, acorn_pairing as pairing, acorn_records as records
from app.wallets import AcornBackend, DEFAULT_RELAY
from test_acorn_pairing import pair, pilot
from test_wallets import login


@pytest.fixture
def linked(request, monkeypatch):
    monkeypatch.setenv('OAKGATE_ACORN_RECORDS', 'true')
    service, client, _, secret = request.getfixturevalue('pair')
    if not records.ready(service):
        pytest.skip('Requires scripts/acorn-records.sql')
    app = client._transport.app
    app.state.wallets.backend = AcornBackend()
    owner = asyncio.run(login(client, app.state.store, secrets.token_hex(16)))
    material = runtime.Acorn.generate_recovery_material()
    material['relay'] = DEFAULT_RELAY
    service.store.insert(owner, material, 'active')

    class Relay:
        events = []
        lose_ack_at = None
        offline = False

        def __init__(self, relays, **kwargs):
            assert relays == [DEFAULT_RELAY]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def query(self, filters, **kwargs):
            if self.offline:
                raise ConnectionError
            f, = filters
            return [e for e in self.events if e.pub_key in f['authors'] and e.kind in f['kinds']
                    and e.tags.get_tag_value_pos('d') in f['#d']]

        def publish(self, event):
            assert event.is_valid()
            self.events.append(event)
            if len(self.events) == self.lose_ack_at:
                raise TimeoutError

    monkeypatch.setattr(runtime, 'ClientPool', Relay)
    def link(account, allowed=grants.PERMISSIONS):
        data = dict(account=account,session='c'*64)
        token = pairing.issue(service,owner)[0].split(':')[-1]
        handle = pairing.exchange(service,dict(data,action='scan',days=1,token=token),secret)['id']
        service.decide(owner,handle,'approve',allowed)
        pairing.exchange(service,dict(data,action='finish',id=handle),secret)
        return handle
    return service, client, owner, secret, link, Relay


PREF = dict(size='large', order='oldest')
REPORT = dict(title='Barbecue', markdown='# Café\n<script>private report</script>')


@pytest.mark.parametrize('lost_ack', [1, 2], ids=['record', 'index'])
def test_scoped_recovery(linked, lost_ack):
    service, client, owner, secret, link, relay = linked
    account = secrets.token_hex(32)
    handle = link(account)
    headers = {'Origin':pairing.ORIGIN, 'Authorization':'Bearer '+secret}

    async def run():
        nonlocal handle
        async with client:
            async def send(op, **fields):
                return await client.post(records.PATH, headers=headers,
                    json={'op':op,'account':account,'id':handle,**fields})
            assert (await send('report.list')).json() == {'reports':[]}
            assert (await send('report.list', account='0'*64)).status_code == 403
            assert (await send('preferences.create', **PREF)).json()['version'] == 1
            assert (await send('preferences.update',size='normal',order='newest',version=1)).json()['version']==2
            assert (await send('preferences.update',**PREF,version=1)).status_code == 409
            assert (await send('preferences.read')).json()['record']['version'] == 2
            before = len(relay.events)
            relay.lose_ack_at = before + lost_ack
            assert (await send('report.create',**REPORT)).status_code == 202
            relay.lose_ack_at = None
            assert len(relay.events) == before + lost_ack
            saved = (await send('report.create',**REPORT)).json()
            # Retry publishes only a missing index, never a second report.
            assert len(relay.events) == before + 2
            body, index = relay.events[-2:]
            assert body.tags.get_tag_value_pos('d') != index.tags.get_tag_value_pos('d')
            assert index.tags.get_tag_value_pos('d') == relay.events[before-1].tags.get_tag_value_pos('d')
            assert (await send('report.create',**REPORT)).json() == saved
            assert (await send('report.list')).json() == {'reports':[saved['record_id']]}
            assert (await send('report.read',record='settings')).status_code == 400
            assert (await send('report.read',record=saved['record_id'])).json()['record']['payload']['markdown']==REPORT['markdown']
            assert not any('private report' in e.serialize() for e in relay.events)
            relay.offline=True
            assert (await send('report.list')).status_code==503
            relay.offline=False
            service.decide(owner,handle,'revoke')
            assert (await send('report.list')).status_code == 403
            handle = link(account,['report.list'])
            assert (await send('report.list')).json()['reports']==[saved['record_id']]
            assert (await send('report.read',record=saved['record_id'])).status_code==403
            assert (await send('report.create',**REPORT)).status_code==403
            service.decide(owner,handle,'revoke')
            other = secrets.token_hex(32)
            handle = link(other)
            assert (await send('report.read',account=other,record=saved['record_id'])).json()['record'] is None
            assert len(relay.events) == before + 2
    asyncio.run(run())


@pytest.mark.parametrize('extra', [
    dict(op='wallet.spend'), dict(op='report.delete'), dict(op='preferences.create', **PREF, token='secret'),
    dict(op='preferences.update', **PREF, version=True), dict(op='report.read',record='settings'),
    dict(op='report.create',title='Demo',markdown='cashuB'+'a'*50),
    dict(op='report.create', title='Demo', markdown='é'*9000),
    dict(op='report.create',title='Demo',markdown='{"proofs":[]}'),
    dict(op='report.list',relay='https://example.org')
])
def test_no_arbitrary_inputs(extra):
    with pytest.raises(ValueError):
        records.validate(dict(account='a'*64,id='b'*32,**extra))


@pytest.mark.skipif(not os.getenv('TASKWELL_HOSTED_TEST_DIR'),reason='Optional Taskwell integration')
def test_taskwell_library_after_new_session(linked,monkeypatch):
    service, client, owner, secret, link, relay = linked
    hosted = Path(os.environ['TASKWELL_HOSTED_TEST_DIR'])
    monkeypatch.syspath_prepend(str(hosted))
    monkeypatch.setattr(sys,'path',sys.path+[str(next((hosted/'.venv/lib').glob('python*/site-packages')))])
    import server
    import pairing as consumer
    import library
    key = secrets.token_hex(32)
    for name,value in dict(PAIRING='true',RECORDS='true',SECRET=secret,BINDING_KEY=key).items():
        monkeypatch.setenv('TASKWELL_ACORN_'+name,value)
    monkeypatch.setattr(server,'SITE',pairing.ORIGIN)
    monkeypatch.setattr(library,'httpx',SimpleNamespace(HTTPError=httpx.HTTPError,
        AsyncClient=lambda **kw:httpx.AsyncClient(transport=client._transport,**kw)))
    account = consumer.reference(bytes.fromhex(key),'account-v1',server.ISSUER,'demo')
    handle = link(account)
    cache={}
    task = server.create_app(cache,'test')
    async def run():
        async with client, httpx.AsyncClient(transport=httpx.ASGITransport(app=task),
                                            base_url='https://taskwell.safebox.dev') as tw:
            def sign_in(sub):
                cache.clear()
                sid = server.random_id()
                csrf = server.random_id()
                cache[server.key('session',sid)] = json.dumps(dict(iss=server.ISSUER,sub=sub,csrf=csrf))
                tw.cookies.set(server.SESSION,sid)
                tw.headers.update({'Origin':server.SITE,'X-Taskwell-CSRF':csrf})
            async def send(op, **fields):
                return await tw.post('/library/data',json=dict(id=handle,op=op,**fields))
            sign_in('demo')
            assert (await tw.get('/library/data')).json()['id']==handle
            assert (await send('preferences.create',**PREF)).status_code==200
            result = (await send('report.create',**REPORT)).json()
            sign_in('someone-else')
            assert (await send('report.read',record=result['record_id'])).status_code==403
            sign_in('demo')
            assert (await send('preferences.read')).json()['record']['payload']==PREF
            record = (await send('report.read',record=result['record_id'])).json()['record']
            assert record['payload']['markdown']==REPORT['markdown']
            service.decide(owner,handle,'revoke')
            assert (await send('report.list')).status_code==403
    asyncio.run(run())


def test_concurrent_save_and_revoke_before_publication(linked, monkeypatch):
    import threading
    from acorn.app_records import AppRecords
    service, client, owner, secret, link, relay = linked
    account = secrets.token_hex(32)
    handle = link(account)
    headers = {'Origin':pairing.ORIGIN, 'Authorization':'Bearer '+secret}
    request = dict(op='report.create', account=account, id=handle, **REPORT)
    entered = threading.Event()
    release = threading.Event()
    original = AppRecords.receipt

    async def pause(self, key):
        entered.set()
        await asyncio.to_thread(release.wait, 5)
        return await original(self, key)

    monkeypatch.setattr(AppRecords, 'receipt', pause)
    async def run():
        async with client:
            first = asyncio.create_task(client.post(records.PATH, headers=headers, json=request))
            try:
                assert await asyncio.to_thread(entered.wait, 3)
                other = await client.post(records.PATH, headers=headers, json=request)
                assert other.status_code == 429
                service.decide(owner, handle, 'revoke')
            finally:
                release.set()
            assert (await first).status_code == 403
            assert not relay.events
    asyncio.run(run())
