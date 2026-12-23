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
        get_pasted_clear_receipt=AsyncMock(return_value=None),
        known_mints={}, load_data=AsyncMock(), accept_token=AsyncMock(return_value=('ok', 41)),
        stage_pasted_clear_token=AsyncMock(return_value={'event_id': 'receipt'}),
        accept_pending_clear_receipt=AsyncMock(return_value={'accepted': True}))
    adapter.wallet = lambda material: wallet
    adapter._fetch_token_states = AsyncMock(side_effect=lambda mint, ys: {
        'states': [{'Y': y, 'state': 'UNSPENT'} for y in ys]})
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
            adapter._fetch_token_states.assert_not_awaited()
            wallet.load_data.assert_not_awaited()
            wallet.stage_pasted_clear_token.assert_not_awaited()
            wallet.accept_token.assert_not_awaited()
            result = await client.post(url, data=confirmation)
            adapter._fetch_token_states.assert_awaited_once()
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
    adapter._fetch_token_states.assert_not_awaited()
    wallet.known_mints['existing'] = 'https://other.example'
    assert asyncio.run(adapter.accept_scanned_token({}, code))['amount'] == 41


@pytest.mark.parametrize('unit', ['sat', CMU])
@pytest.mark.parametrize('states,status,message', [
    (['SPENT'] * 3, 409, 'This token has already been spent'),
    (['SPENT', 'UNSPENT', 'UNSPENT'], 409, 'Part of this token'),
    (['PENDING', 'SPENT', 'UNSPENT'], 409, 'still processing'),
    (['UNSPENT'], 503, 'No redemption was attempted'),
    (None, 503, 'No redemption was attempted'),
])
def test_preflight_stops_before_redemption(tmp_path, caplog, unit, states, status, message):
    async def run():
        client, sessions, _, backend = setup(tmp_path)
        adapter, wallet = adapter_with_wallet()
        backend.inspect_scanned_token = adapter.inspect_scanned_token
        backend.accept_scanned_token = adapter.accept_scanned_token
        code = make_token(unit)

        async def fetch(mint, ys):
            assert mint == MINT and len(ys) == 3 and all(len(y) == 66 for y in ys)
            if states is None:
                raise TimeoutError(code)
            return {'states': [{'Y': y, 'state': state} for y, state in zip(ys, states)]}
        adapter._fetch_token_states.side_effect = fetch
        async with aclosing(client):
            await login(client, sessions)
            await client.post('/account/acorn/create', data=form())
            review = await client.post('/account/scan', data=form(lightning_payment=code))
            adapter._fetch_token_states.assert_not_awaited()
            ticket = re.search('name="ticket" value="([^"]+)"', review.text)[1]
            data = form(ticket=ticket, confirmed='yes')
            result = await client.post('/account/scan/accept', data=data)
            assert result.status_code == status and message in result.text
            assert code not in result.text + caplog.text
            assert 'already submitted' in (await client.post('/account/scan/accept', data=data)).text
        adapter._fetch_token_states.assert_awaited_once()
        wallet.stage_pasted_clear_token.assert_not_awaited()
        wallet.accept_pending_clear_receipt.assert_not_awaited()
        wallet.accept_token.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize('state', ['SPENT', 'PENDING', 'UNAVAILABLE'])
def test_existing_clear_receipt_preserved(state):
    adapter, wallet = adapter_with_wallet()
    code = make_token(CMU)
    wallet.get_pasted_clear_receipt.return_value = {'status': 'pending', 'event_id': 'original'}
    adapter._fetch_token_states.side_effect = lambda mint, ys: {
        'states': [{'Y': y, 'state': state} for y in ys]}
    # Leave an existing receipt to the inbox worker when enabled.
    result = asyncio.run(adapter.accept_scanned_token({}, code, background_recovery=True))
    assert result['token_status'] == ('SPENT_RECEIPT' if state == 'SPENT' else 'RECOVERY')
    wallet.accept_pending_clear_receipt.assert_not_awaited()
    # A wallet without a worker can still recover inline by the original receipt ID.
    assert asyncio.run(adapter.accept_scanned_token({}, code))['accepted']
    wallet.accept_pending_clear_receipt.assert_awaited_once_with('original')
    wallet.get_pasted_clear_receipt.return_value['status'] = 'accepted'
    assert asyncio.run(adapter.accept_scanned_token({}, code, background_recovery=True))['accepted']
    wallet.stage_pasted_clear_token.assert_not_awaited()


def test_instance_only_clear_keeps_original_route():
    adapter, wallet = adapter_with_wallet()
    code = make_token(CMU, mint='http://mint.internal:3338')
    assert asyncio.run(adapter.accept_scanned_token({}, code))['accepted']
    adapter._fetch_token_states.assert_not_awaited()
    wallet.stage_pasted_clear_token.assert_awaited_once_with(code)


def test_checkstate_public_transport(monkeypatch):
    fetch = AsyncMock(return_value={'states': []})
    monkeypatch.setattr('app.send.public_json', fetch)
    asyncio.run(AcornBackend._fetch_token_states(MINT, ['public-id']))
    fetch.assert_awaited_once_with(MINT + '/v1/checkstate', body={'Ys': ['public-id']},
                                   timeout=5, max_bytes=1024 * 1024)


def test_spent_clear_with_pending_receipt_does_not_repeat_swap(tmp_path, monkeypatch):
    async def run():
        monkeypatch.setenv('OAKGATE_ECASH_RECEIVE_ENABLED', 'true')
        monkeypatch.setenv('OAKGATE_CLEAR_RECEIVE_ENABLED', 'true')
        client, sessions, _, backend = setup(tmp_path)
        adapter, wallet = adapter_with_wallet()
        backend.clear_receiving_available = True
        backend.inspect_scanned_token = adapter.inspect_scanned_token
        backend.accept_scanned_token = adapter.accept_scanned_token
        wallet.get_pasted_clear_receipt.return_value = {'status': 'pending', 'event_id': 'original'}
        adapter._fetch_token_states.side_effect = lambda mint, ys: {
            'states': [{'Y': y, 'state': 'SPENT'} for y in ys]}
        async with aclosing(client):
            await login(client, sessions)
            await client.post('/account/acorn/create', data=form())
            code = make_token(CMU)
            review = await client.post('/account/scan', data=form(lightning_payment=code))
            ticket = re.search('name="ticket" value="([^"]+)"', review.text)[1]
            result = await client.post('/account/scan/accept', data=form(ticket=ticket, confirmed='yes'))
            assert result.status_code == 409 and 'reports this token as spent' in result.text
            assert 'pending receipt' in result.text and code not in result.text
            wallet.stage_pasted_clear_token.assert_not_awaited()
            wallet.accept_pending_clear_receipt.assert_not_awaited()
    asyncio.run(run())


def test_token_states_have_french_translations():
    from app.localization import translations_for
    from app.scan import TOKEN_MESSAGES
    french = translations_for('fr')
    for message in TOKEN_MESSAGES.values():
        assert french.gettext(message) != message
