import asyncio
import base64
import hashlib
import os
from contextlib import aclosing
from unittest.mock import AsyncMock

import pytest
from acorn.models import Proof, TokenV3, TokenV3Token
from acorn.token_codec import encode_cashu_token
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.float_receive import MINT, UNIT, KEYSET, start, open_packet
from app.request_store import RequestStore
from test_wallets import form, login, setup

BASE = '/account/receive/float/'


def envelope(ticket, mint=MINT, unit=UNIT, keyset=KEYSET, amount=1, *, count=None, duplicate=False):
    proof = Proof(id=keyset, amount=amount, secret='a'*64, C='02' * 33)
    token = encode_cashu_token(TokenV3(unit=unit, token=[TokenV3Token(mint=mint, proofs=[proof])]), 'cashuB')
    header = b''
    if count is not None:
        header = bytes([83, count])
        tokens = []
        for i in range(count):
            proof.secret = f'{0 if duplicate else i:064x}'
            tokens.append(encode_cashu_token(TokenV3(unit=unit, token=[
                TokenV3Token(mint=mint, proofs=[proof])]), 'cashuB'))
        token = chr(10).join(tokens)
    target = base64.b64decode(ticket['public'])
    sender = ec.generate_private_key(ec.SECP256R1())
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), target[16:])
    pub = sender.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=target,
               info=b'SmartThing sweep v1' if header else b'SmartThing float v1').derive(sender.exchange(ec.ECDH(), peer))
    nonce = os.urandom(12)
    packet = header + pub + nonce + AESGCM(key).encrypt(nonce, token.encode(), target + pub + header)
    assert header or len(packet) <= 512
    return base64.b64encode(packet).decode(), hashlib.sha256(packet).hexdigest().upper()


def test_collect(tmp_path):
    async def run():
        client, sessions, service, backend = setup(tmp_path)
        backend.accept_scanned_token = AsyncMock(side_effect=[
            {'accepted': False, 'token_status': 'RECOVERY'}, {'accepted': True, 'amount': 1}])
        async with aclosing(client):
            owner = await login(client, sessions)
            await client.post('/account/acorn/create', data=form())
            assert 'id="float-receive"' in (await client.get('/account/receive')).text
            assert (await client.post(BASE+'start', data={'csrf': 'bad'})).status_code == 403
            ticket = (await client.post(BASE+'start', data=form())).json()
            ident = ticket['ticket']
            assert (await client.post(BASE+'start', data=form())).json() == ticket
            packet, digest = envelope(ticket)
            receipt = {'ticket': ident, 'digest': digest}
            for wrong in [dict(unit='sat'), dict(mint='https://other.example'),
                          dict(keyset='0011223344556677'), dict(amount=2)]:
                bad = envelope(ticket, **wrong)[0]
                assert (await client.post(BASE+'accept', data=form(ticket=ident, packet=bad))).status_code == 400
            other = start(service.store, 'second-owner')
            item = RequestStore(service.store).get('second-owner', other['ticket'])
            with pytest.raises(InvalidTag):
                open_packet(item, packet)
            assert (await client.post(BASE+'accept', data=form(ticket=other['ticket'], packet=packet))).status_code == 400
            assert (await client.post(BASE+'accept', data=form(ticket=ident, packet=packet[:-4]+'AAAA'))).status_code == 400
            backend.accept_scanned_token.assert_not_called()
            pay = form(ticket=ident, packet=packet)
            assert (await client.post(BASE+'accept', data=pay)).status_code == 409
            assert not (await client.post('/float/receipt', json=receipt)).json()['confirmed']
            assert (await client.post(BASE+'start', data=form())).json()['resume']
            assert (await client.post(BASE+'accept', data=form(ticket=ident, packet=envelope(ticket)[0]))).status_code == 400
            assert (await client.post(BASE+'accept', data=form(ticket=ident))).json()['confirmed']
            assert (await client.post(BASE+'accept', data=pay)).json()['confirmed']
            assert backend.accept_scanned_token.await_count == 2
            assert all(i['id'] != ident for i in RequestStore(service.store).recent(owner))
            assert 'private' not in RequestStore(service.store).get(owner, ident)
            assert (await client.post(BASE+'start', data=form())).json()['ticket'] != ident
            client.cookies.clear()
            assert (await client.post('/float/receipt', json=receipt)).json()['confirmed']
            assert not (await client.post('/float/receipt', json={**receipt, 'digest':'0'*64})).json()['confirmed']
    asyncio.run(run())


@pytest.mark.parametrize('count', [1, 2, 32])
def test_pos_sweep(tmp_path, count):
    async def run():
        client, sessions, service, backend = setup(tmp_path)
        backend.accept_scanned_token = AsyncMock(side_effect=[
            {'accepted': True, 'amount': 0}, {'accepted': True, 'amount': count}])
        async with aclosing(client):
            await login(client, sessions)
            await client.post('/account/acorn/create', data=form())
            ticket = (await client.post(BASE+'start', data=form())).json()
            ident = ticket['ticket']
            async def accept(packet=''):
                return await client.post(BASE+'accept', data=form(ticket=ident, packet=packet))
            for invalid in [dict(count=0), dict(count=33), dict(count=2, duplicate=True),
                            dict(count=1, amount=2), dict(count=2, unit='sat')]:
                assert (await accept(envelope(ticket, **invalid)[0])).status_code == 400
            packet, _ = envelope(ticket, count=count)
            changed = bytearray(base64.b64decode(packet))
            changed[1] = 1 if count != 1 else 2
            assert (await accept(base64.b64encode(changed).decode())).status_code == 400
            backend.accept_scanned_token.assert_not_called()
            assert (await accept(packet)).status_code == 409
            assert (await client.post(BASE+'start', data=form())).json()['resume']
            assert (await accept()).json() == {'confirmed': True, 'amount': count}
            assert (await accept(packet)).json() == {'confirmed': True, 'amount': count}
            calls = backend.accept_scanned_token.await_args_list
            assert len(calls) == 2 and calls[0].args[1] == calls[1].args[1]
            from acorn.token_codec import decode_cashu_token
            assert len(decode_cashu_token(calls[0].args[1]).get_proofs()) == count
    asyncio.run(run())
