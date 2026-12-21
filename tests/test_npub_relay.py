"""Explicit public relay search, with fake networks and no wallet spending."""
import asyncio
from contextlib import aclosing
from unittest.mock import AsyncMock

import pytest
from stroma import Keys, RelayClient

from app.clear_balances import asset_id
from app.npub_lookup import lookup_url, profile_addresses
from app.send import NpubError, RelayPrompt
from app.clear_routing import ClearRouteError
from test_clear_payments import MINT, UNIT
from test_npub_payments import local_setup, NPUB, KEY
from test_openetr import signed
from test_wallets import form

RELAY = 'relay.getsafebox.app'


@pytest.mark.parametrize('url', ['ws://relay.example', 'https://relay.example', 'localhost',
    '127.0.0.1', '10.2.3.4', 'relay.local', 'relay.example:8080', 'user@relay.example',
    'relay.example?token=x', 'relay.example#x', 'relay.example\\@localhost', 'relay.example\n.evil'])
def test_relay_url_restrictions(url):
    with pytest.raises(ValueError):
        lookup_url(url)


def test_only_signed_matching_profile_supplies_hints(monkeypatch):
    event = signed(kind=0, content='{"nip05":"alice@pay.example","lud16":"alice@ln.example"}')
    fake = signed(kind=0, time=101, content='{"nip05":"eve@bad.example"}').data()
    fake['content'] = '{"nip05":"bob@bad.example"}'
    wrong = signed(kind=0, time=102, key='02'*32, content='{"nip05":"mallory@bad.example"}')
    old = signed(kind=0, time=90, content='{"nip05":"old@bad.example"}')
    query = AsyncMock(return_value=[old.data(), event.data(), wrong.data(), fake])
    monkeypatch.setattr(RelayClient, 'query_unverified', query)
    assert asyncio.run(profile_addresses(RELAY, event.pub_key)) == ['alice@pay.example', 'alice@ln.example']
    query.assert_awaited_once_with({'authors':[event.pub_key], 'kinds':[0], 'limit':1}, limit=4)


@pytest.mark.parametrize('asset', ['', asset_id(MINT, UNIT)])
def test_retry_public_relay_and_confirm_verified_wallet(tmp_path, monkeypatch, asset):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=None)
        async with aclosing(client):
            event = signed(kind=0, content='{"nip05":"alice@other.example"}')
            npub = Keys(pub_k=event.pub_key).public_key_bech32()
            fetch.return_value['names']['alice'] = event.pub_key
            fetch.return_value['relays'] = {event.pub_key: [wallets.default_relay]}
            query = AsyncMock(side_effect=[[], [event.data()]])
            monkeypatch.setattr(RelayClient, 'query_unverified', query)
            data = form(address=npub, amount='3', comment='Test memo', asset=asset)
            first = await client.post('/account/send', data=data)
            assert 'Try a relay' in first.text and 'No funds will be sent' in first.text
            assert 'value="Test memo"' in first.text and 'value="3"' in first.text
            query.assert_not_awaited()
            missing = await client.post('/account/send', data=dict(data, npub_relay='relay.example'))
            assert 'Try another relay' in missing.text and 'value="wss://relay.example"' in missing.text
            service.discover.assert_not_awaited()
            result = await client.post('/account/send', data=dict(data, npub_relay=RELAY))
            assert result.status_code == 303
            url = result.headers['location']
            review = await client.get(url)
            assert npub in review.text and 'alice@other.example' in review.text
            backend.send_payment.assert_not_awaited()
            ident = url.split('=')[1]
            payment = service.get(owner, ident)
            assert payment['relay'] == wallets.default_relay and payment['pubkey'] == event.pub_key
            assert payment['route'] == ('clear' if asset else 'ecash')
            assert (await service.send(owner, ident))['state'] == 'sent'
            backend.send_payment.assert_awaited_once()
            assert service.discover.await_count == 2 and query.await_count == 2
            fetch.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('reason', ['wrong-key', 'no-capability', 'unapproved', 'timeout', 'changed', 'instance'])
def test_no_payment_on_unverified_relay_destination(tmp_path, monkeypatch, reason):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=None)
        async with aclosing(client):
            hints = AsyncMock(return_value=['alice@other.example'])
            monkeypatch.setattr('app.send.profile_addresses', hints)
            mint = 'http://clear:3338' if reason == 'instance' else MINT
            backend.clear_balances.return_value[0]['mint'] = mint
            if reason == 'timeout':
                hints.side_effect = TimeoutError
            if reason == 'wrong-key':
                fetch.return_value['names']['alice'] = 'cd'*32
                fetch.return_value['relays']['cd'*32] = [wallets.default_relay]
            if reason == 'no-capability':
                fetch.return_value.pop('clear')
            if reason == 'unapproved':
                fetch.return_value['relays'][KEY.public_key_hex()] = ['wss://'+RELAY]
            async def prepare():
                return await service.prepare(owner, NPUB, '1', '', asset=asset_id(mint, UNIT), npub_relay=RELAY)
            if reason == 'changed':
                payment = await prepare()
                fetch.return_value['names']['alice'] = 'cd'*32
                fetch.return_value['relays']['cd'*32] = [wallets.default_relay]
                with pytest.raises(NpubError):
                    await service.send(owner, payment['id'])
                assert service.get(owner, payment['id'])['state'] == 'prepared'
            elif reason == 'instance':
                with pytest.raises(ClearRouteError):
                    await prepare()
                hints.assert_not_awaited()
            else:
                with pytest.raises(RelayPrompt):
                    await prepare()
            fetch.assert_not_awaited()
            backend.send_payment.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('recipient,status', [('b'*64, 'active'), ('b'*64, 'pending'), ('bearer:'+'c'*64, 'active')])
def test_relay_input_never_overrides_local_wallet(tmp_path, monkeypatch, recipient, status):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=recipient, status=status)
        async with aclosing(client):
            hints = AsyncMock()
            monkeypatch.setattr('app.send.profile_addresses', hints)
            if status == 'pending' or recipient.startswith('bearer:'):
                with pytest.raises(NpubError) as exc:
                    await service.prepare(owner, NPUB, '1', '', npub_relay=RELAY)
                assert not isinstance(exc.value, RelayPrompt)
            else:
                item = await service.prepare(owner, NPUB, '1', '', npub_relay=RELAY)
                assert item['discovery_source'] == 'local-npub'
            hints.assert_not_awaited()
            service.discover.assert_not_awaited()
            fetch.assert_not_awaited()
    asyncio.run(run())
