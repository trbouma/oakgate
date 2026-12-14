"""Characterize the login / wallet boundary before adding persistent bindings."""
import asyncio
from contextlib import closing

from app import custody
from test_wallets import form, login, setup


USER = {'iss': 'https://identity.example', 'sub': 'user-1'}
# Frozen value from the pre-resolver implementation. Do not derive in this test.
LEGACY_OWNER = 'a8f3863680fef7ec168d9e26ea738a0aa89d3d3a65cfeaf73569a9bcd74d1d93'


def test_legacy_key_uses_issuer_and_subject_only():
    user = dict(USER, email='name@example.org', owner='untrusted', name='Example')
    assert custody.identity_key(user) == LEGACY_OWNER
    assert custody.resolve_wallet_owner(user) == LEGACY_OWNER
    assert custody.resolve_wallet_owner(dict(user, iss='https://other.example')) != LEGACY_OWNER
    assert custody.resolve_wallet_owner(dict(user, sub='user-2')) != LEGACY_OWNER


def test_verification_checks_account_and_wallet_independently(monkeypatch):
    legacy = {'owner': LEGACY_OWNER}
    assert custody.matches_wallet_context(USER, legacy)
    assert not custody.matches_wallet_context(USER, {})
    # A lookup that returns the same wallet for another account cannot
    # substitute for the original issuer/subject check.
    monkeypatch.setattr(custody, 'resolve_wallet_owner', lambda user: 'wallet-b')
    context = custody.wallet_context(USER)
    assert context == {'account_key': LEGACY_OWNER, 'owner': 'wallet-b'}
    assert custody.matches_wallet_context(USER, context)
    assert not custody.matches_wallet_context(dict(USER, sub='other'), context)
    assert not custody.matches_wallet_context(USER, legacy)
    assert not custody.matches_wallet_context(USER, {'owner': 'wallet-b'})
    monkeypatch.setattr(custody, 'resolve_wallet_owner', lambda user: 'wallet-c')
    assert not custody.matches_wallet_context(USER, context)


def test_existing_wallet_opens_without_rewriting_custody(tmp_path):
    async def run():
        client, sessions, service, backend = setup(tmp_path)
        store = service.store
        store.insert(LEGACY_OWNER, {'npub': 'npub-existing', 'relay': service.default_relay}, 'active')

        def snapshot():
            with closing(store.connect()) as db:
                return [dict(row) for row in db.execute('SELECT * FROM wallets').fetchall()]

        original = snapshot()
        async with client:
            await login(client, sessions)
            page = await client.get('/account', params={'owner': 'other'})
            assert page.status_code == 200 and '1,234' in page.text
            await login(client, sessions, issuer='https://other.example')
            page = await client.get('/account', params={'owner': LEGACY_OWNER})
            assert 'Connect my Acorn' in page.text and '1,234' not in page.text
        assert snapshot() == original
        assert backend.created == 0 and not backend.initialized
    asyncio.run(run())


def test_setup_retry_and_preferences_with_distinct_storage_owner(tmp_path, monkeypatch):
    # Simulate the future lookup only at the route boundary. No mapping is stored.
    monkeypatch.setattr('app.wallet_routes.resolve_wallet_owner', lambda user: 'wallet-b')

    async def run():
        client, sessions, service, backend = setup(tmp_path)
        store = service.store
        async with client:
            account = await login(client, sessions)
            result = await client.post('/account/preferences',
                data=form(handle='Example', language='en', currency='CAD'))
            assert result.status_code == 200
            assert store.currency(account) == 'CAD' and store.currency('wallet-b') == 'USD'
            assert store.preference('wallet-b') == 'Example' and not store.preference(account)
            assert store.get(account) is None and store.get('wallet-b') is None
            backend.down = True
            result = await client.post('/account/acorn/create', data=form(owner='forged'))
            assert result.status_code == 503 and store.get('wallet-b')['status'] == 'pending'
            backend.down = False
            result = await client.post('/account/acorn/retry', data=form())
            assert result.status_code == 303
            assert store.get('wallet-b')['status'] == 'active'
            assert store.get(account) is None and store.get('forged') is None
            assert backend.created == 1
            assert '1,234' in (await client.get('/account')).text
    asyncio.run(run())
