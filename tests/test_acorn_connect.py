"""Use only a disposable PostgreSQL database prepared per docs/083."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import os
import secrets
import time

from cryptography.fernet import Fernet
import httpx
import pytest
from sqlalchemy.engine import make_url

from app import acorn_connect as connect
from app.acorn_connect_admin import disable, register
from app.acorn_connect_routes import PATH
from app.config import AuthSettings
from app.custody import CustodyStore
from app.database import PostgresConnection, StorageError, postgres_engine
from app.main import create_app
from app.sessions import MemoryStore
from app.wallets import WalletService
from test_wallets import Backend, login, setup

ORIGIN = 'https://oakgate.example'
REFUSED = connect.Refused


def test_disabled_and_sqlite_do_not_mount(monkeypatch, tmp_path):
    for flag in ('false', 'true'):
        monkeypatch.setenv('OAKGATE_ACORN_CONNECT', flag)
        client, sessions, service, _ = setup(tmp_path)
        async def check():
            async with client:
                await login(client, sessions)
                assert (await client.get(PATH)).status_code == 404
                prefs = await client.get('/account/preferences')
                assert prefs.status_code == 200 and PATH not in prefs.text
        asyncio.run(check())


def test_permissions_and_registry_validation():
    for invalid in ([], ['report.read'] * 2, ['report.update'], ['wallet.spend'], ['*']):
        with pytest.raises(REFUSED):
            connect.scopes(invalid)
    for origin in ('http://app.example', 'https://app.example/path', 'https://a@b.example'):
        with pytest.raises(REFUSED):
            register(None, 'app', 'App', origin, 'a'*64, ['report.read'])
    with pytest.raises(REFUSED):
        connect.digest('keycloak-secret')


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    url = os.getenv('OAKGATE_TEST_CONNECT_URL')
    if not url:
        pytest.skip('Requires disposable Acorn Connect PostgreSQL test database')
    admin_url = os.environ['OAKGATE_CONNECT_ADMIN_URL']
    target = make_url(url)
    assert target.database.endswith('_test')
    assert make_url(admin_url).set(username=target.username, password='test') == target.set(password='test')
    admin = postgres_engine(admin_url)
    store = CustodyStore(tmp_path, Fernet.generate_key(), database_url=url, explicit_bindings=True)
    monkeypatch.setenv('OAKGATE_ACORN_CONNECT', 'true')
    sessions = MemoryStore()
    app = create_app(settings=AuthSettings(ORIGIN, client_secret='test'), store=sessions,
                     wallets=WalletService(store, Backend()))
    service = app.state.acorn_connect
    assert service
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN)
    suffix = secrets.token_hex(10)
    owner = asyncio.run(login(client, sessions, suffix))
    store.insert(owner, {'npub': suffix}, 'active')
    args = dict(app_id='app'+suffix, origin=f'https://app{suffix}.example',
                account_ref=secrets.token_hex(16), secret=secrets.token_hex(32))
    with closing(PostgresConnection(admin.connect())) as db, db:
        register(db, args['app_id'], 'Taskwell', args['origin'], args['secret'],
                 ['report.create', 'report.read', 'preferences.read'])
    request = dict(args, owner=owner, wallet_id=sha256(suffix.encode()).hexdigest(),
                   permissions=['report.read', 'report.create'], days=1)
    try:
        yield service, request, args, client, sessions, admin
    finally:
        store.database.close()
        admin.dispose()


def test_consent_bound_to_holder_and_revoke(pilot):
    service, request, args, client, sessions, _ = pilot
    handle, code = service.request_access(**request)
    auth = dict(args, handle=handle, permission='report.read')
    with pytest.raises(REFUSED):
        service.authorize(**auth)

    async def run():
        async with client:
            page = await client.get(PATH)
            assert page.status_code == 200 and code in page.text and args['origin'] in page.text
            assert 'Taskwell' in page.text and args['secret'] not in page.text
            assert page.headers['x-frame-options'] == 'DENY' and 'no-store' in page.headers['cache-control']
            assert PATH in (await client.get('/account/preferences')).text
            form = dict(id=handle, action='approve', permission='report.read', csrf='csrf-test')
            async def submit(**updates):
                return (await client.post(PATH, data={**form, **updates}, headers={'origin': ORIGIN})).status_code
            assert (await client.post(PATH, data=form)).status_code == 403
            assert await submit(csrf='invalid') == 403
            assert await submit(permission='preferences.read') == 409
            assert await submit(owner=request['owner']) == 400
            cookies = httpx.Cookies(client.cookies)
            await login(client, sessions, 'different')
            assert code not in (await client.get(PATH)).text
            assert await submit() == 409
            client.cookies.clear()
            client.cookies.update(cookies)
            assert await submit() == 303
            assert await submit() == 409
            assert service.authorize(**auth).wallet_id == request['wallet_id']
            for override in (dict(permission='report.create'), dict(secret='a'*64),
                             dict(account_ref='b'*32), dict(origin='https://other.example'),
                             dict(app_id='other'), dict(permission='wallet.spend')):
                with pytest.raises(REFUSED):
                    service.authorize(**{**auth, **override})
            assert 'Revoke access' in (await client.get(PATH)).text
            form.pop('permission')
            assert await submit(action='revoke') == 303
            with pytest.raises(REFUSED):
                service.authorize(**auth)
            assert 'Revoked' in (await client.get(PATH)).text
            client.cookies.clear()
            assert (await client.get(PATH)).status_code == 401
    asyncio.run(run())


def test_registration_expiry_and_disable(pilot, monkeypatch):
    service, request, args, _, _, admin = pilot
    owner = request['owner']
    with closing(service.store.connect()) as db, db, pytest.raises(StorageError):
        db.execute("UPDATE acorn_connect.applications SET disabled_at=0 WHERE app_id=?", (args['app_id'],))
    for override in (dict(secret='a'*64), dict(permissions=['preferences.update']),
                     dict(days=31), dict(wallet_id='a'*64), dict(account_ref='user@example.com')):
        with pytest.raises(REFUSED):
            service.request_access(**{**request, **override})
    handle, _ = service.request_access(**request)
    with pytest.raises(REFUSED):
        service.request_access(**request)
    service.decide(owner, handle, 'deny')
    with pytest.raises(REFUSED):
        service.decide(owner, handle, 'approve', ['report.read'])
    handle, _ = service.request_access(**request)
    now = int(time.time())
    monkeypatch.setattr(connect, 'time', type('Clock', (), {'time': lambda: now}))
    now += 301
    with pytest.raises(REFUSED):
        service.decide(owner, handle, 'approve', ['report.read'])
    for reason in ('expire', 'disable'):
        handle, _ = service.request_access(**request)
        service.decide(owner, handle, 'approve', ['report.read'])
        service.authorize(**args, handle=handle, permission='report.read')
        if reason == 'expire':
            now += 86400
        else:
            with closing(PostgresConnection(admin.connect())) as db, db:
                disable(db, args['app_id'])
        with pytest.raises(REFUSED):
            service.authorize(**args, handle=handle, permission='report.read')
    with pytest.raises(REFUSED):
        service.request_access(**request)


def test_racing_approval_and_replaced_wallet(pilot):
    service, request, args, _, _, _ = pilot
    handle, _ = service.request_access(**request)
    def approve(_):
        try:
            service.decide(request['owner'], handle, 'approve', ['report.read'])
            return True
        except REFUSED:
            return False
    with ThreadPoolExecutor(2) as workers:
        assert sorted(workers.map(approve, range(2))) == [False, True]
    with closing(service.store.connect()) as db, db:
        db.execute('UPDATE wallets SET wallet_id=? WHERE owner=?', (secrets.token_hex(32), request['owner']))
    with pytest.raises(REFUSED):
        service.authorize(**args, handle=handle, permission='report.read')


def test_backend_disconnect_and_fresh_consent(pilot):
    service, request, args, _, _, _ = pilot
    first, _ = service.request_access(**request)
    service.decide(request['owner'], first, 'approve', ['report.create'])
    operation = dict(args, permission='report.create')
    original = service.authorize(**operation, handle=first)
    with pytest.raises(REFUSED):
        service.disconnect(**{**args, 'account_ref': 'f'*32}, handle=first)
    for _ in range(2):
        service.disconnect(**args, handle=first)
    second, _ = service.request_access(**request)
    assert second != first
    service.decide(request['owner'], second, 'approve', ['report.create'])
    assert service.authorize(**operation, handle=second) == original
    with pytest.raises(REFUSED):
        service.authorize(**operation, handle=first)


def test_missing_registry_keeps_existing_wallet_available(pilot, monkeypatch):
    service, request, _, _, sessions, _ = pilot
    wallets = WalletService(service.store, Backend())
    monkeypatch.setattr(connect, 'QUERY', 'SELECT * FROM acorn_connect.missing_table')
    app = create_app(settings=AuthSettings(ORIGIN, client_secret='test'), store=sessions, wallets=wallets)
    assert app.state.acorn_connect is None
    assert service.store.get(request['owner'])['status'] == 'active'
