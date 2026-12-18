"""Signed POS checkout against the gift created in the isolated wallet trial."""
import base64
import json
import secrets
import time
from types import SimpleNamespace
import bolt11
from app.gift_payer import GiftPayer
from unittest.mock import AsyncMock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from httpx import ASGITransport, AsyncClient

from app.clear_balances import asset_id
from app.pos_card_payment import reserve as reserve_personal
from app.pos_receiving import TerminalRequests
from trials.test_gift_settlement import CASH, RED, BLUE, RELAY, balances
from trials.test_gift_nfc import ORIGIN


async def exercise_checkout(application, monkeypatch, assets, lab, engine, worker, raw, *, inactive=False):
    wallets, mints, journal = lab
    monkeypatch.setenv('OAKGATE_GIFT_POS', 'true')
    monkeypatch.setenv('OAKGATE_GIFT_POS_CASH_FEE_CAP', '4')
    monkeypatch.setenv('OAKGATE_GIFT_POS_CLEAR_FEE_CAP', '4')
    monkeypatch.setenv('OAKGATE_GIFT_POS_URL', worker)
    assert not application().state.gift_pos_enabled
    monkeypatch.setenv('OAKGATE_GIFT_POS_URL', worker.replace('funding@', 'checkout@'))
    app = application()
    assert app.state.gift_pos_enabled
    state = app.state
    state.rates = None
    state.send.clear_assets = AsyncMock(return_value=[
        dict(mint=a[0], unit=a[1], id=asset_id(*a), display_name='Clear', display_unit='credits')
        for a in (RED, BLUE)])
    invoices = {}
    paid = []
    from acorn import acorn as module
    monkeypatch.setattr(module, 'is_public_relay_url', lambda url: url == RELAY)
    from app import gift_pos
    failures = []
    original_pay = gift_pos._pay
    async def trace(*args):
        try:
            return await original_pay(*args)
        except Exception as exc:
            failures.append(exc)
            raise
    monkeypatch.setattr(gift_pos, '_pay', trace)
    async def invoice(owner, amount, request_id):
        tags = bolt11.Tags()
        tags.add(bolt11.TagChar.payment_hash, secrets.token_hex(32))
        tags.add(bolt11.TagChar.payment_secret, secrets.token_hex(32))
        tags.add(bolt11.TagChar.description, 'Test sale')
        code = bolt11.encode(bolt11.Bolt11(currency='bc', date=int(time.time()),
            amount_msat=amount * 1000, tags=tags), private_key='03'*32)
        invoices[request_id] = dict(invoice=code, id=request_id, owner=owner, amount=amount,
                                    expiry=time.time()+300, history_written=False)
        return invoices[request_id]
    state.payments.request_invoice = invoice
    state.payments.store.get = invoices.get

    async def quote(wallet, code, amount, groups, *args, **kw):
        key = mints[CASH[0]].id
        proofs = sorted(groups[key], key=lambda p: -p.amount)
        assert proofs[0].amount >= amount+2
        return (key, SimpleNamespace(quote=code, fee_reserve=0), amount+1, 1,
                proofs[:1], proofs[1:], 1, CASH[0]+'/melt')

    async def melt(wallet, **kw):
        payment = next(p for p in invoices.values() if p['invoice'] == kw['quote'])
        payment['history_written'] = True
        return dict(state='PAID', source='fixture', payload=dict(payment_preimage='33'*32))
    monkeypatch.setattr(GiftPayer, '_select_melt_candidate', quote)
    monkeypatch.setattr(GiftPayer, '_resolve_melt_submission', melt)
    monkeypatch.setattr(GiftPayer, '_mint_supports_nut08', AsyncMock(return_value=False))
    monkeypatch.setattr(GiftPayer, '_upsert_pending_melt', AsyncMock())
    monkeypatch.setattr(GiftPayer, '_remove_pending_melt', AsyncMock())
    for method in ('pay_multi_invoice', 'send_payment_request'):
        original = getattr(GiftPayer, method)
        async def track(wallet, code, _method=original, **kwargs):
            paid.append(code)
            return await _method(wallet, code, **kwargs)
        monkeypatch.setattr(GiftPayer, method, track)
    async def settle(owner):
        material = wallets.material['holder']
        await wallets.discover_clear(material)
        await wallets.settle_clear(material)
    state.ecash.wake_owner = lambda owner: None
    original_create = wallets.create_clear_request
    async def create(*args):
        try:
            return await original_create(*args)
        except Exception as exc:
            failures.append(exc)
            raise
    monkeypatch.setattr(wallets, 'create_clear_request', create)
    pos = state.pos
    merchant = 'b' * 64
    device = ec.generate_private_key(ec.SECP256R1())

    def encode(data):
        return base64.urlsafe_b64encode(data).decode().rstrip('=')

    def sign(challenge):
        der = device.sign(challenge['message'].encode(), ec.ECDSA(hashes.SHA256()))
        r, s = utils.decode_dss_signature(der)
        return dict(challenge=challenge['challenge'], signature=encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big')))

    public = encode(device.public_key().public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint))
    key = pos.provision(merchant, 'Gift trial')
    token = pos.activate(key, public, **sign(pos.activation_challenge(key, public)))['session']

    async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as client:
        async def call(op, expected=200, **fields):
            body = json.dumps(fields, separators=(',', ':'))
            result = await client.post('/api/pos/v1/' + op, headers={'Authorization': 'Bearer ' + token},
                json=dict(payload=body, **sign(pos.challenge(token, op, body))))
            if result.status_code != expected and failures:
                raise failures[-1]
            assert result.status_code == expected, result.text
            return result.json()

        async def balance(card=raw, confirmed='yes', expected=200):
            return await call('card-balance', expected=expected, confirmed=confirmed,
                              card_payload=base64.b64encode(card).decode())

        await balance(confirmed='no', expected=400)
        await balance(b'OGG1' + bytes(96), expected=403)
        state.gift_pos_enabled = False
        try:
            await balance(expected=403)
        finally:
            state.gift_pos_enabled = True
        initial = await balance()
        if inactive:
            assert initial == dict(gift_status='inactive', deadline=None)
            assert not invoices and not paid
            return
        assert set(initial) == {'gift_status', 'deadline', 'sats', 'clear'}
        assert initial['gift_status'] == 'active' and initial['deadline'] > time.time()
        assert initial['sats'] == (5 if CASH in assets else 0)
        assert {(r['mint'], r['unit']): r['amount'] for r in initial['clear']} == {
            a: '8' for a in assets if a != CASH}
        with engine.connect() as db:
            assert db.exec_driver_sql('SELECT accepted_at FROM gift_lifecycle').scalar_one() is None
            assert not db.exec_driver_sql('SELECT count(*) FROM gift_reservations').scalar_one()
        assert not invoices and not paid
        codes = {}
        async def receipt(asset, amount):
            key = secrets.token_hex(16)
            result = await call('receive', request_key=key, asset='' if asset == CASH else asset_id(*asset),
                                currency='SATS', quoted_rate='', amount=str(amount))
            if result['state']=='preparing' and failures:
                raise failures[-1]
            assert result['state'] == 'pending' and result['code'] and result['qr'], (result['state'], list(result))
            codes[key] = result['code']
            return key

        async def tap(key, card=raw):
            return (await call('card-pay', request_key=key, card_payload=base64.b64encode(card).decode()))['state']

        assert 'card_checkout' not in await call('receive-config')
        assert await tap(await receipt(assets[0], 99)) == 'insufficient-balance'
        if BLUE not in assets:
            missing = await receipt(BLUE, 1)
            assert await tap(missing) == 'no-credits'
            assert (await call('receipt', request_key=missing))['state'] == 'pending'
        with engine.connect() as db:
            assert not db.exec_driver_sql('SELECT count(*) FROM gift_reservations').scalar_one()
            assert db.exec_driver_sql('SELECT accepted_at FROM gift_lifecycle').scalar_one() is None
        terminal = dict(id=key.split('.')[1], owner=merchant)
        tickets = TerminalRequests(state.wallets.store)
        def personal_attempt(sale):
            row = tickets.find(terminal, sale)
            return reserve_personal(state.wallets.store, terminal, row,
                                    dict(owner='fixture-personal', wallet_id='fixture-wallet'))[1]

        taken = await receipt(assets[0], 1)
        assert personal_attempt(taken)
        assert await tap(taken) == 'review'
        assert not paid
        if CASH in assets:
            with monkeypatch.context() as low:
                low.setenv('OAKGATE_GIFT_POS_CASH_FEE_CAP', '0')
                expensive = await receipt(CASH, 1)
                count = mints[CASH[0]].count
                assert await tap(expensive) == 'review'
                assert mints[CASH[0]].count == count
                with engine.connect() as db:
                    assert db.exec_driver_sql("SELECT count(*) FROM gift_reservations WHERE outcome='failed'").scalar_one() == 1
                    assert db.exec_driver_sql('SELECT accepted_at FROM gift_lifecycle').scalar_one() is None
        received = {}
        for asset in assets:
            amount = 8 if assets == (RED,) else 1
            sale = await receipt(asset, amount)
            assert await tap(sale, b'OGG1' + bytes(96)) == 'review'
            assert (await call('receipt', request_key=sale))['state'] == 'pending'
            failures.clear()
            outcome = await tap(sale)
            if failures:
                raise failures[-1]
            assert outcome == 'submitted'
            if asset != CASH:
                await gift_pos.reconcile_pending(state)
                with engine.connect() as db:
                    assert db.exec_driver_sql('SELECT count(*) FROM gift_reservations WHERE outcome IS NULL').scalar_one() == 1
                assert await balance() == dict(gift_status='pending', deadline=initial['deadline'])
                await settle(merchant)
                await gift_pos.reconcile_pending(state)
                with engine.connect() as db:
                    assert db.exec_driver_sql('SELECT count(*) FROM gift_reservations WHERE outcome IS NULL').scalar_one() == 0
            remaining = await balance()
            assert remaining['deadline'] == initial['deadline']
            if assets == (RED,):
                assert remaining == dict(gift_status='exhausted', deadline=initial['deadline'])
            else:
                assert remaining['gift_status'] == 'active'
                if asset == CASH:
                    assert 0 < remaining['sats'] < initial['sats']
                else:
                    assert next(r for r in remaining['clear'] if r['mint'] == asset[0])['amount'] == '7'
            assert not personal_attempt(sale)
            assert paid[-1] == codes[sale]
            swaps = mints[asset[0]].count
            assert await tap(sale) == 'submitted'
            assert mints[asset[0]].count == swaps
            assert paid.count(codes[sale]) == 1
            assert (await call('receipt', request_key=sale))['state'] in ('detected','complete')
            if asset != CASH:
                received[asset] = amount
            assert await balances(wallets, 'holder') == received
        if assets == (RED,):
            assert await tap(await receipt(RED, 1)) == 'no-credits'
            assert await balances(wallets, 'gift') == {}
        with engine.connect() as db:
            assert db.exec_driver_sql("SELECT count(*) FROM gift_reservations WHERE outcome='paid'").scalar_one() == len(assets)
            assert db.exec_driver_sql("SELECT accepted_at IS NOT NULL FROM gift_lifecycle").scalar_one()
            deadline = db.exec_driver_sql("SELECT deadline FROM gift_lifecycle").scalar_one()
        # A timeout after a committed swap is not proof of failure.
        # Neither a repeat of the same sale nor a new sale may send again.
        if len(assets) > 1:
            uncertain = await receipt(RED, 1)
            mint = mints[RED[0]]
            original_handle = mint.handle
            def lose_response(request):
                response = original_handle(request)
                if request.url.path == '/v1/swap':
                    import httpx
                    raise httpx.ReadTimeout('Local mint reply lost after commit')
                return response
            monkeypatch.setattr(mint, 'handle', lose_response)
            failures.clear()
            count = mints[RED[0]].count
            assert await tap(uncertain) == 'review'
            if mint.count != count+1 and failures:
                raise failures[-1]
            assert mint.count == count+1
            assert await tap(uncertain) == 'review'
            assert await tap(await receipt(BLUE, 1)) == 'review'
            assert paid.count(codes[uncertain]) == 1
            await gift_pos.reconcile_pending(state)
            with engine.connect() as db:
                assert db.exec_driver_sql('SELECT count(*) FROM gift_reservations WHERE outcome IS NULL').scalar_one() == 1
        if assets == (CASH,):
            with monkeypatch.context() as patch:
                patch.setattr(gift_pos, '_now', lambda db: deadline)
                assert await balance() == dict(gift_status='expired', deadline=deadline)
        from app import gift_decisions
        monkeypatch.setattr(gift_decisions, '_now', lambda db: deadline)
        monkeypatch.setattr(gift_pos, '_now', lambda db: deadline)
        assert await tap(await receipt(assets[0], 1)) == 'review'
        assert await balances(wallets, 'holder') == received
