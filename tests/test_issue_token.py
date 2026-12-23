import asyncio
from contextlib import aclosing, closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.clear_balances import asset_id
from app.wallets import AcornBackend
from test_send import prepared
from test_wallets import form, login


@pytest.mark.parametrize('clear', [False, True, 'brazil'])
def test_issue_review_copy_and_forget(tmp_path, clear):
    async def run():
        client, sessions, wallets, backend, owner, service, _ = await prepared(tmp_path)
        async with aclosing(client):
            client._transport.app.state.send = service
            mint, unit = 'https://clear.example', 'cmu-0123456789abcdef'
            if clear == 'brazil':
                mint, unit = 'https://brazil-mint.safebox.dev', 'cmu-008057f10479383f'
            asset = asset_id(mint, unit) if clear else ''
            wallets.clear_balances = AsyncMock(return_value=[dict(
                mint=mint, unit=unit, amount=150, display_name='Inference', display_unit='credits')])
            backend.clear_sending_available = True
            token = 'cashuB' + ('A' * 2200 if clear else 'SyntheticToken_123-=')
            wallet = SimpleNamespace(
                load_data=AsyncMock(), issue_token=AsyncMock(return_value=token),
                quote_ecash_transfer=AsyncMock(return_value=dict(
                    mint=backend.mint, recipient_amount=99, token_amount=100, sender_fee=1,
                    receiver_fee=1, total_amount=101)),
                quote_clear_funding=AsyncMock(return_value=SimpleNamespace(
                    mint=mint, unit=unit, token_amount=100, sender_fee=0, receiver_fee=0,
                    input_keyset='input', output_keyset='output')),
                export_clear_token=AsyncMock(return_value={'token': token}))
            adapter = AcornBackend()
            adapter.wallet = lambda material: wallet
            backend.quote_token, backend.issue_token = adapter.quote_token, adapter.issue_token
            assert 'Issue token' in (await client.get('/account/send')).text
            page = await client.get('/account/send?issue=1&asset=' + asset)
            assert 'Review token' in page.text and 'id="address"' not in page.text
            assert 'send-card.js' not in page.text
            data = form(payment_method='token', amount='100', asset=asset)
            assert (await client.post('/account/send', data={**data, 'address': 'a@example.org'})).status_code == 400
            response = await client.post('/account/send', data=data)
            assert response.status_code == 303
            url = response.headers['location']
            ident = url.split('=')[1]
            review = await client.get(url)
            assert ('100 credits' if clear else '101 sats') in review.text
            assert token not in review.text
            wallet.issue_token.assert_not_awaited()
            wallet.export_clear_token.assert_not_awaited()
            for _ in range(2):
                result = await client.post('/account/send/confirm', data=form(payment=ident))
                assert result.headers['location'] == url and token not in url
                page = await client.get(url)
                assert 'no-store' in page.headers['cache-control']
                assert f'data-receive-copy="{token}"' in page.text
                assert ('nearby-refill.js' in page.text) == (clear == 'brazil')
                assert (f'data-route="payment/{ident}"' in page.text) == (clear == 'brazil')
                assert ('id="wallet-reconnect"' in page.text) == (clear == 'brazil')
                assert ('data-credits="100"' in page.text) == (clear == 'brazil')
                assert 'receive-copy.js' in page.text and token + '</textarea>' in page.text
            if clear:
                assert 'QR unavailable' in page.text
                wallet.export_clear_token.assert_awaited_once_with(
                    mint=mint, unit=unit, amount=100, keyset='input', memo='Cashu token')
                wallet.issue_token.assert_not_awaited()
            else:
                assert '<svg' in page.text and 'Tap the QR code' in page.text
                wallet.issue_token.assert_awaited_once_with(
                    99, comment='Cashu token', fee_quote=wallet.quote_ecash_transfer.return_value)
                wallet.export_clear_token.assert_not_awaited()
            backend.send_payment.assert_not_awaited()
            with closing(wallets.store.connect()) as db:
                row = db.execute('SELECT encrypted FROM outgoing_payments WHERE id=?', (ident,)).fetchone()
                assert token.encode() not in row['encrypted']
            assert token not in (await client.get('/account/payment-review')).text
            forget = '/account/send/forget-token'
            assert (await client.post(forget, data={'payment': ident})).status_code == 403
            await login(client, sessions, sub='other')
            assert (await client.get(url)).status_code == 404
            assert (await client.post(forget, data=form(payment=ident))).status_code == 404
            await login(client, sessions)
            assert (await client.post(forget, data=form(payment=ident))).status_code == 303
            assert 'token' not in await service.send(owner, ident)
            assert token not in (await client.get(url)).text
    asyncio.run(run())


def test_changed_quote_and_uncertain_issue(tmp_path, caplog):
    async def run():
        client, _, wallets, backend, owner, service, _ = await prepared(tmp_path)
        async with aclosing(client):
            backend.issue_token = AsyncMock(side_effect=TimeoutError('cashuBSECRET'))
            quote = dict(mint=backend.mint, token_amount=10, total_amount=11, sender_fee=1, receiver_fee=1)
            backend.quote_token = AsyncMock(return_value=quote)
            payment = await service.prepare(owner, '', '10', '', payment_method='token')
            backend.quote_token.return_value = dict(quote, total_amount=12, sender_fee=2)
            with pytest.raises(ValueError):
                await service.send(owner, payment['id'])
            backend.issue_token.assert_not_awaited()
            backend.quote_token.return_value = quote
            for _ in range(2):
                assert (await service.send(owner, payment['id']))['state'] == 'unknown'
            backend.issue_token.assert_awaited_once()
            backend.send_payment.assert_not_awaited()
            assert 'cashuBSECRET' not in caplog.text
    asyncio.run(run())


def test_cash_face_value_respects_mint_fees():
    async def run():
        adapter = AcornBackend()
        wallet = SimpleNamespace(load_data=AsyncMock())
        adapter.wallet = lambda material: wallet
        for fee in (0, 1, 2):
            async def quote(net):
                return dict(token_amount=net + fee, receiver_fee=fee, recipient_amount=net)
            wallet.quote_ecash_transfer = quote
            result = await adapter.quote_token({}, 100)
            assert result['token_amount'] == 100 and result['recipient_amount'] == 100 - fee
        with pytest.raises(ValueError):
            await adapter.quote_token({}, 1)
    asyncio.run(run())


def test_wallet_home_and_direct_token_navigation(tmp_path):
    async def run():
        client, sessions, wallets, backend, owner, service, _ = await prepared(tmp_path)
        async with aclosing(client):
            client._transport.app.state.send = service
            backend.issue_token = AsyncMock()
            for path in ('/account', '/account/transactions', '/account/send?issue=1',
                         '/account/receive', '/account/preferences'):
                page = await client.get(path)
                assert page.status_code == 200
                assert 'class="brand-icon" href="/account" aria-label="Balances"' in page.text
                assert 'class="brand-disclosure"' not in page.text
                if path == '/account':
                    actions, content = page.text.split('<main>', 1)
                    assert 'class="wallet-actions balance-actions"' in actions
                    for url in ('scan', 'receive', 'send', 'send?issue=1'):
                        assert actions.count(f'class="primary-action" href="/account/{url}"') == 1
                    assert 'href="/account/send"' not in content
                    assert 'href="/account/send?issue=1"' not in content
                else:
                    assert 'wallet-actions balance-actions' not in page.text
                if path in ('/account', '/account/transactions'):
                    assert 'href="/account/send">Send payment</a>' in page.text
                    assert 'href="/account/send?issue=1">Issue token</a>' in page.text
                if path.endswith('issue=1'):
                    assert '<h1>Issue token</h1>' in page.text and 'Review token' in page.text
            service.clear_assets = AsyncMock(side_effect=RuntimeError())
            page = await client.get('/account/send?issue=1')
            assert 'Clear balances are unavailable' in page.text
            assert 'Review token' in page.text and 'id="address"' not in page.text
            backend.issue_token.assert_not_awaited()
    asyncio.run(run())
