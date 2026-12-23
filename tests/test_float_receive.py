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


def envelope(ticket, mint=MINT, unit=UNIT, keyset=KEYSET, amount=1):
    proof = Proof(id=keyset, amount=amount, secret='a'*64, C='02' * 33)
    token = encode_cashu_token(TokenV3(unit=unit, token=[TokenV3Token(mint=mint, proofs=[proof])]), 'cashuB')
    target = base64.b64decode(ticket['public'])
    sender = ec.generate_private_key(ec.SECP256R1())
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), target[16:])
    pub = sender.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=target,
               info=b'SmartThing float v1').derive(sender.exchange(ec.ECDH(), peer))
    nonce = os.urandom(12)
    packet = pub + nonce + AESGCM(key).encrypt(nonce, token.encode(), target + pub)
    assert len(packet) <= 512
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
