"""Directory-free npub delivery using a signed inbox and synthetic wallet balances."""
import asyncio
from contextlib import aclosing
from unittest.mock import AsyncMock

import pytest
from stroma import Keys, RelayClient

from app.clear_balances import asset_id
from app.clear_routing import ClearRouteError
from app.npub_lookup import signed_inbox
from app.send import NpubError
from test_clear_payments import MINT, UNIT
from test_npub_payments import local_setup, form
from test_openetr import signed

HOME = 'wss://spurline.safebox.dev'
SEARCH = 'wss://lookup.example'


def inbox(*relays, time=100, key='01'*32):
    return signed(kind=10050, content='', time=time, key=key,
                  tags=[['relay', r] for r in relays] or [['alt', 'withdrawn']])


def address(event):
    return Keys(pub_k=event.pub_key).public_key_bech32()


@pytest.mark.parametrize('asset', ['', asset_id(MINT, UNIT)])
@pytest.mark.parametrize('lookup', ['', SEARCH, 'lookup.example'])
def test_direct_inbox_review_and_one_shot_send(tmp_path, monkeypatch, asset, lookup):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=None)
        event = inbox('wss://unapproved.example', HOME)
        query = AsyncMock(return_value=[event.data()])
        monkeypatch.setattr(RelayClient, 'query_unverified', query)
        async with aclosing(client):
            # The browser submits even empty hidden fields on the Send form.
            data = dict(csrf='csrf-test', address=address(event), amount='3', asset=asset,
                        comment='', payment_method='auto', card_payload='')
            prompt = await client.post('/account/send', data=data)
            assert 'Send directly to npub' in prompt.text
            assert '/static/npub-relay.js' in prompt.text
            assert f'placeholder="{HOME}"' in prompt.text
            query.assert_not_awaited()
            data.update(npub_relay=lookup, direct_inbox='1')
            oversized = await client.post('/account/send', data=dict(data, extra='1'))
            assert oversized.status_code == 400 and 'Too many fields' in oversized.text
            query.assert_not_awaited()
            result = await client.post('/account/send', data=data)
            assert result.status_code == 303
            url = result.headers['location']
            review = await client.get(url)
            assert HOME in review.text and address(event) in review.text
            assert 'You may lose funds' in review.text
            ident = url.split('=')[1]
            payment = service.get(owner, ident)
            assert payment['inbox_lookup'] == (SEARCH if lookup else HOME)
            assert payment['inbox_event'] == event.id and payment['relay'] == HOME
            assert payment['pubkey'] == event.pub_key and 'wallet_address' not in payment
            assert payment['route'] == ('clear' if asset else 'ecash')
            if asset:
                assert payment['mint'] == MINT and payment['unit'] == UNIT
            else:
                assert payment['fee_quote']['recipient_amount'] == 3
            backend.send_payment.assert_not_awaited()
            for _ in range(2):
                response = await client.post('/account/send/confirm', data=form(payment=ident))
                assert response.status_code == 303
            assert service.get(owner, ident)['state'] == 'sent'
            backend.send_payment.assert_awaited_once()
            sent = backend.send_payment.await_args.args[1]
            assert sent['pubkey'] == event.pub_key and sent['relay'] == HOME
            assert query.await_count == 2
            assert query.await_args.args[0] == {'authors':[event.pub_key], 'kinds':[10050], 'limit':1}
            service.discover.assert_not_awaited()
            service.receiver.wake_owner.assert_not_called()
            fetch.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('change', ['missing', 'new-event', 'withdrawn', 'other-relay', 'disabled', 'timeout'])
def test_changed_inbox_never_sends(tmp_path, monkeypatch, change):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=None)
        event = inbox(HOME)
        query = AsyncMock(return_value=[event.data()])
        monkeypatch.setattr(RelayClient, 'query_unverified', query)
        async with aclosing(client):
            item = await service.prepare(owner, address(event), '1', '', direct_inbox=True)
            if change == 'missing':
                query.return_value = []
            elif change == 'disabled':
                backend.direct_sending_available = False
            elif change == 'timeout':
                query.side_effect = TimeoutError
            else:
                wallets.allowed_relays.add(SEARCH)
                relays = {'new-event':[HOME], 'withdrawn':[], 'other-relay':[SEARCH]}[change]
                query.return_value = [event.data(), inbox(*relays, time=101).data()]
            with pytest.raises(NpubError):
                await service.send(owner, item['id'])
            assert service.get(owner, item['id'])['state'] == 'prepared'
            backend.send_payment.assert_not_awaited()
            service.discover.assert_not_awaited()
            fetch.assert_not_awaited()
    asyncio.run(run())


def test_only_matching_signed_inbox_with_approved_relay(monkeypatch):
    event = inbox(HOME)
    forged = event.data()
    forged['tags'] = [['relay', SEARCH]]
    query = AsyncMock(return_value=[forged, inbox(HOME, key='02'*32).data(),
                                   signed(kind=0, tags=[['relay', HOME]]).data()])
    monkeypatch.setattr(RelayClient, 'query_unverified', query)
    assert asyncio.run(signed_inbox(SEARCH, event.pub_key, {HOME, SEARCH})) is None
    query.return_value = [inbox(SEARCH).data()]
    assert asyncio.run(signed_inbox(SEARCH, event.pub_key, {HOME})) is None


def test_direct_inbox_restrictions_and_retry(tmp_path, monkeypatch):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=None)
        query = AsyncMock(return_value=[])
        monkeypatch.setattr(RelayClient, 'query_unverified', query)
        npub = address(inbox(HOME))
        async with aclosing(client):
            mint = 'http://clear:3338'
            backend.clear_balances.return_value[0]['mint'] = mint
            with pytest.raises(ClearRouteError):
                await service.prepare(owner, npub, '1', '', asset=asset_id(mint, UNIT), direct_inbox=True)
            for kwargs in [{'npub_relay':'127.0.0.1'}, {'payment_method':'lightning'}, {'expected_pubkey':'ab'*32}]:
                with pytest.raises(NpubError):
                    await service.prepare(owner, npub, '1', '', direct_inbox=True, **kwargs)
            query.assert_not_awaited()
            response = await client.post('/account/send', data=form(address=npub, amount='1',
                                         direct_inbox='1', npub_relay=SEARCH))
            assert 'No signed inbox' in response.text and 'value="1" checked' in response.text
            assert SEARCH in response.text
            backend.send_payment.assert_not_awaited()
            service.discover.assert_not_awaited()
            fetch.assert_not_awaited()
    asyncio.run(run())
