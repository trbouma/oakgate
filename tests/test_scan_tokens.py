import asyncio
import base64
import re
from contextlib import aclosing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from acorn.models import Proof, TokenV3, TokenV3Token
from acorn.token_codec import encode_cashu_token

from app.wallets import AcornBackend, WalletInputError
from test_wallets import form, login, setup

MINT = 'https://mint.example'
CMU = 'cmu-0123456789abcdef'


def make_token(unit, fmt='cashuB', mint=MINT, amounts=(32, 8, 2)):
    proofs = [Proof(id='0011223344556677', amount=value, secret=f'private-{i}', C='02' * 33)
              for i, value in enumerate(amounts)]
    return encode_cashu_token(TokenV3(unit=unit, token=[TokenV3Token(mint=mint, proofs=proofs)]), fmt)


def adapter_with_wallet():
    adapter = AcornBackend(MINT)
    wallet = SimpleNamespace(
        known_mints={}, load_data=AsyncMock(), accept_token=AsyncMock(return_value=('ok', 41)),
        stage_pasted_clear_token=AsyncMock(return_value={'event_id': 'receipt'}),
        accept_pending_clear_receipt=AsyncMock(return_value={'accepted': True}))
    adapter.wallet = lambda material: wallet
    return adapter, wallet


@pytest.mark.parametrize('unit', ['sat', CMU])
@pytest.mark.parametrize('camera', [True, False])
@pytest.mark.parametrize('fmt', ['cashuA', 'cashuB'])
def test_scan_token_review_and_accept_once(tmp_path, unit, camera, fmt):
    async def run():
        client, sessions, _, backend = setup(tmp_path)
        adapter, wallet = adapter_with_wallet()
        backend.inspect_scanned_token = adapter.inspect_scanned_token
        backend.accept_scanned_token = adapter.accept_scanned_token
        async with aclosing(client):
            await login(client, sessions)
            await client.post('/account/acorn/create', data=form())
            page = await client.get('/account/scan')
            assert 'Paste from clipboard' in page.text
            code = make_token(unit, fmt)
            if camera:
                data = form(acquired_payload=base64.b64encode(code.encode()).decode(), symbology='qr_code')
            else:
                code = 'cashu:' + code
                data = form(lightning_payment=' ' + code + ' ')
            review = await client.post('/account/scan', data=data)
            assert review.status_code == 200 and MINT in review.text and '42 ' in review.text
            assert ('sats' if unit == 'sat' else unit) in review.text
            assert code not in review.text and 'private-' not in review.text
            ticket = re.search('name="ticket" value="([^"]+)"', review.text)[1]
            url = '/account/scan/accept'
            assert (await client.post(url, data=form(ticket=ticket))).status_code == 400
            confirmation = form(ticket=ticket, confirmed='yes')
            await login(client, sessions, sub='other')
            await client.post('/account/acorn/create', data=form())
            assert (await client.post(url, data=confirmation)).status_code == 404
            await login(client, sessions)
            wallet.load_data.assert_not_awaited()
            wallet.stage_pasted_clear_token.assert_not_awaited()
            wallet.accept_token.assert_not_awaited()
            result = await client.post(url, data=confirmation)
            assert result.status_code == 303 and result.headers['location'] == '/account'
            assert 'already submitted' in (await client.post(url, data=confirmation)).text
            if unit == 'sat':
                wallet.load_data.assert_awaited_once_with(force_profile_creation=False)
                wallet.accept_token.assert_awaited_once_with(code)
                wallet.stage_pasted_clear_token.assert_not_awaited()
            else:
                wallet.stage_pasted_clear_token.assert_awaited_once_with(code)
                wallet.accept_pending_clear_receipt.assert_awaited_once_with('receipt')
                wallet.accept_token.assert_not_awaited()
    asyncio.run(run())


def test_token_errors_do_not_echo_value_or_retry(tmp_path, caplog):
    async def run():
        client, sessions, _, backend = setup(tmp_path)
        adapter, wallet = adapter_with_wallet()
        backend.inspect_scanned_token = adapter.inspect_scanned_token
        backend.accept_scanned_token = adapter.accept_scanned_token
        async with aclosing(client):
            await login(client, sessions)
            await client.post('/account/acorn/create', data=form())
            for code in ['cashuBSECRET', make_token('usd'), make_token('sat', mint='https://user@mint.example'),
                         make_token(CMU, amounts=(0,))]:
                error = await client.post('/account/scan', data=form(lightning_payment=code))
                assert error.status_code == 400 and code not in error.text and 'name="ticket"' not in error.text
            code = make_token('sat')
            wallet.accept_token.side_effect = TimeoutError(code)
            review = await client.post('/account/scan', data=form(lightning_payment=code))
            ticket = re.search('name="ticket" value="([^"]+)"', review.text)[1]
            data = form(ticket=ticket, confirmed='yes')
            response = await client.post('/account/scan/accept', data=data)
            assert response.status_code == 503 and code not in response.text and code not in caplog.text
            await client.post('/account/scan/accept', data=data)
            wallet.accept_token.assert_awaited_once()
    asyncio.run(run())


def test_legacy_sats_and_unrecognized_mint():
    adapter, wallet = adapter_with_wallet()
    assert adapter.inspect_scanned_token(make_token(None, 'cashuA'))['unit'] == 'sat'
    code = make_token('sat', mint='https://other.example')
    with pytest.raises(WalletInputError):
        asyncio.run(adapter.accept_scanned_token({}, code))
    wallet.accept_token.assert_not_awaited()
    wallet.known_mints['existing'] = 'https://other.example'
    assert asyncio.run(adapter.accept_scanned_token({}, code))['amount'] == 41
