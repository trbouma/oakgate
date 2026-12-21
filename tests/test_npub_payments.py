"""Local public wallet destinations, using synthetic payments only."""
import asyncio
from contextlib import aclosing, closing
from unittest.mock import Mock

import pytest
from stroma import Keys

from app.clear_balances import asset_id
from app.ecash import EcashReceiver
from app.send import PaymentInputError
from test_clear_payments import clear_setup, MINT, UNIT
from test_wallets import form

KEY = Keys(pub_k='ab' * 32)
NPUB = KEY.public_key_bech32()
RECIPIENT = 'b' * 64


async def local_setup(tmp_path, *, recipient=RECIPIENT, status='active'):
    client, wallets, backend, owner, service, fetch = await clear_setup(tmp_path)
    service.receiver = EcashReceiver(wallets)
    service.receiver.wake_owner = Mock()
    if recipient:
        wallets.store.insert(recipient, {'npub': NPUB, 'relay': wallets.default_relay}, status)
    return client, wallets, backend, owner, service, fetch


@pytest.mark.parametrize('mint', [None, MINT, 'http://mint:3338'])
def test_review_and_confirm_local_npub_without_a_handle(tmp_path, mint):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path)
        async with aclosing(client):
            if mint:
                backend.clear_balances.return_value[0]['mint'] = mint
            asset = asset_id(mint, UNIT) if mint else ''
            page = await client.get('/account/send')
            assert 'name="address" type="text"' in page.text and 'Acorn wallet npub' in page.text
            response = await client.post('/account/send', data=form(
                address=' '+NPUB.upper()+' ', amount='4', comment='Thanks', asset=asset))
            assert response.status_code == 303
            url = response.headers['location']
            review = await client.get(url)
            assert NPUB in review.text and RECIPIENT not in review.text
            ident = url.split('=')[1]
            item = service.get(owner, ident)
            assert item['route'] == ('clear' if mint else 'ecash')
            assert item['pubkey'] == KEY.public_key_hex() and item['relay'] == wallets.default_relay
            assert item['amount'] == 4 and item['comment'] == 'Thanks'
            if mint:
                assert item['mint'] == mint and item['unit'] == UNIT
            else:
                assert item['fee_quote']['recipient_amount'] == 4
            backend.send_payment.assert_not_awaited()
            for _ in range(2):
                result = await client.post('/account/send/confirm', data=form(payment=ident))
                assert result.status_code == 303
            assert service.get(owner, ident)['state'] == 'sent'
            backend.send_payment.assert_awaited_once()
            service.receiver.wake_owner.assert_called_once_with(RECIPIENT)
            service.discover.assert_not_awaited()
            fetch.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('recipient,status', [(None, 'active'), (RECIPIENT, 'pending'), ('bearer:'+'c'*64, 'active')])
def test_unknown_social_inactive_and_bearer_keys_are_not_destinations(tmp_path, recipient, status):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path, recipient=recipient, status=status)
        async with aclosing(client):
            wallets.store.save_handle(owner, 'Alice', social_npub=NPUB)
            for asset in ('', asset_id(MINT, UNIT)):
                with pytest.raises(PaymentInputError, match='cannot receive'):
                    await service.prepare(owner, NPUB, '1', '', asset=asset)
            service.discover.assert_not_awaited()
            fetch.assert_not_awaited()
            backend.send_payment.assert_not_awaited()
    asyncio.run(run())


def test_local_npub_never_falls_back_to_lightning_or_card_discovery(tmp_path):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path)
        async with aclosing(client):
            for address in [NPUB[:-1], NPUB[:-1]+('q' if NPUB[-1]!='q' else 'p'), 'N'+NPUB[1:]]:
                with pytest.raises(PaymentInputError, match='valid wallet npub'):
                    await service.prepare(owner, address, '1', '')
            for kwargs in [{'payment_method': 'lightning'}, {'expected_pubkey': KEY.public_key_hex()}]:
                with pytest.raises(PaymentInputError):
                    await service.prepare(owner, NPUB, '1', '', **kwargs)
            response = await client.post('/account/send', data=form(address='nsec1secret', amount='1'))
            assert response.status_code == 400 and 'nsec1secret' not in response.text
            service.receiver.enabled = False
            with pytest.raises(PaymentInputError):
                await service.prepare(owner, NPUB, '1', '')
            service.receiver.enabled = True
            backend.direct_sending_available = False
            with pytest.raises(PaymentInputError):
                await service.prepare(owner, NPUB, '1', '')
            service.discover.assert_not_awaited()
            fetch.assert_not_awaited()
            backend.send_payment.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('change', ['inactive', 'identity', 'relay', 'unapproved', 'clear-disabled'])
def test_recheck_local_npub_before_spending(tmp_path, change):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path)
        async with aclosing(client):
            mint = 'http://clear:3338' if change == 'inactive' else MINT
            backend.clear_balances.return_value[0]['mint'] = mint
            asset = asset_id(mint, UNIT) if change in ('inactive', 'clear-disabled') else ''
            item = await service.prepare(owner, NPUB, '1', '', asset=asset)
            if change == 'identity':
                backend.public_identity = lambda material: {'hex': 'cd'*32}
            elif change in ('relay', 'unapproved'):
                material = wallets.store.get(RECIPIENT)['material']
                material['relay'] = 'wss://alternative.example'
                if change == 'relay':
                    wallets.allowed_relays.add(material['relay'])
                with closing(wallets.store.connect()) as db, db:
                    db.execute('UPDATE wallets SET encrypted=? WHERE owner=?',
                               (wallets.store.seal(RECIPIENT, material), RECIPIENT))
            elif change == 'clear-disabled':
                service.receiver.clear_enabled = False
            else:
                with closing(wallets.store.connect()) as db, db:
                    db.execute("UPDATE wallets SET status='pending' WHERE owner=?", (RECIPIENT,))
            with pytest.raises(PaymentInputError):
                await service.send(owner, item['id'])
            assert service.get(owner, item['id'])['state'] == 'prepared'
            backend.send_payment.assert_not_awaited()
            service.receiver.wake_owner.assert_not_called()
    asyncio.run(run())


@pytest.mark.parametrize('asset', ['', asset_id(MINT, UNIT)])
def test_npub_does_not_bypass_reviewed_handle_payment(tmp_path, asset):
    async def run():
        client, wallets, backend, owner, service, fetch = await local_setup(tmp_path)
        async with aclosing(client):
            wallets.store.save_handle(RECIPIENT, 'Bob')
            first = await service.prepare(owner, 'bob@oakgate.example', '2', '', asset=asset)
            with closing(wallets.store.connect()) as db, db:
                db.execute("UPDATE outgoing_payments SET state='reviewed' WHERE id=?", (first['id'],))
            with pytest.raises(PaymentInputError, match='already set aside'):
                other = await service.prepare(owner, NPUB, '2', '', asset=asset)
                await service.send(owner, other['id'])
            backend.send_payment.assert_not_awaited()
    asyncio.run(run())
