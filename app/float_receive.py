"""CrowPanel Float and Waveshare POS collection. Only the wallet service opens the BLE envelope."""
import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from contextlib import closing

from acorn.models import TokenV3, TokenV3Token
from acorn.token_codec import decode_cashu_token, encode_cashu_token
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, HTTPException, Request

from app.custody import Busy
from app.record_routes import account
from app.request_store import RequestStore
from app.wallet_routes import checked_form
from app.wallets import AcornBackend

router = APIRouter()
MINT = 'https://brazil-mint.safebox.dev'
UNIT = 'cmu-008057f10479383f'
KEYSET = '01cce3f368fe30d2557424c024ad6f6d5320f7934129c7d6b914fd9e2e5e3354e7'
PURPOSE = 'smartthing-float-v1'


def public_ticket(item):
    key = serialization.load_der_private_key(bytes.fromhex(item['private']), password=None)
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return key, bytes.fromhex(item['id']) + public


def open_packet(item, encoded):
    if len(encoded) > 44000:
        raise ValueError()
    packet = base64.b64decode(encoded, validate=True)
    sweep = packet[:1] == b'S'
    header = packet[:2] if sweep else b''
    data = packet[len(header):]
    if not 93 < len(data) <= (32900 if sweep else 512) or data[0] != 4:
        raise ValueError()
    count = header[1] if sweep else 1
    if not 1 <= count <= 32:
        raise ValueError()
    private, ticket = public_ticket(item)
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data[:65])
    info = b'SmartThing sweep v1' if sweep else b'SmartThing float v1'
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=ticket, info=info).derive(
        private.exchange(ec.ECDH(), peer))
    plain = AESGCM(key).decrypt(data[65:77], data[77:], ticket + data[:65] + header)
    codes = plain.decode('ascii').split('\n')
    if len(codes) != count:
        raise ValueError()
    proofs = []
    for code in codes:
        if len(code) > 1024 or not code.startswith('cashuB') or AcornBackend.inspect_scanned_token(code) != {
                'mint': MINT, 'unit': UNIT, 'amount': 1}:
            raise ValueError()
        notes = decode_cashu_token(code).get_proofs()
        if len(notes) != 1 or notes[0].id != KEYSET:
            raise ValueError()
        proofs.extend(notes)
    if len({p.secret for p in proofs}) != count:
        raise ValueError()
    # One deterministic token and one recoverable Acorn swap for the whole batch.
    code = codes[0] if count == 1 else encode_cashu_token(
        TokenV3(unit=UNIT, token=[TokenV3Token(mint=MINT, proofs=proofs)]), 'cashuB')
    return code, hashlib.sha256(packet).hexdigest().upper()


def transition(custody, owner, item, state, **fields):
    # The encrypted ticket and state change together. Drop key and packet on completion.
    ident = item['id']
    sealed = custody.seal(owner, dict(id=ident, purpose=PURPOSE, **fields))
    with closing(custody.connect()) as db, db:
        changed = db.execute('UPDATE wallet_requests SET state=?,encrypted=? WHERE id=? AND owner=? AND state=?',
                             (state, sealed, ident, owner, item['state'])).rowcount
    if changed != 1:
        raise HTTPException(409, 'Retry collection')


def start(custody, owner):
    # A lost browser session must rediscover the original ticket, even after
    # more than 30 unrelated requests. The owner lease serializes creation.
    with closing(custody.connect()) as db:
        row = db.execute("SELECT id FROM wallet_requests WHERE owner=? AND state IN ('float-open','float-held') "
                         "ORDER BY created DESC LIMIT 1", (owner,)).fetchone()
    if row:
        item = RequestStore(custody).get(owner, row['id'])
    else:
        private = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        item = dict(id=secrets.token_hex(16), purpose=PURPOSE, private=private.hex())
        with closing(custody.connect()) as db, db:
            db.execute('INSERT INTO wallet_requests VALUES(?,?,?,?,?)',
                       (item['id'], owner, 'float-open', time.time(), custody.seal(owner, item)))
    return {'ticket': item['id'], 'public': base64.b64encode(public_ticket(item)[1]).decode(),
            'resume': 'packet' in item}


@router.post('/account/receive/float/{action}', include_in_schema=False)
async def collect(request: Request, action: str):
    session, service, owner, material = await account(request)
    form = await checked_form(request, session, max_bytes=65536 if action == 'accept' else 2048)
    if action not in ('start', 'accept'):
        raise HTTPException(404)
    try:
        lease = service.store.acquire(owner)
    except Busy:
        raise HTTPException(409, 'Wallet busy') from None
    try:
        if action == 'start':
            return start(service.store, owner)
        ident = form.get('ticket', '')
        item = RequestStore(service.store).get(owner, ident)
        if item['purpose'] != PURPOSE:
            raise ValueError()
        encoded = form.get('packet') or item.get('packet')
        if item['state'] == 'float-complete':
            if encoded and hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest().upper() == item['digest']:
                return {'confirmed': True, 'amount': item.get('amount', 1)}
            raise ValueError()
        if item['state'] not in ('float-open', 'float-held') or not encoded:
            raise ValueError()
        code, digest = open_packet(item, encoded)
        amount = AcornBackend.inspect_scanned_token(code)['amount']
        if item['state'] == 'float-open':
            transition(service.store, owner, item, 'float-held', private=item['private'], packet=encoded, digest=digest)
            item['state'] = 'float-held'
        elif item['digest'] != digest:
            raise ValueError()
        try:
            service.relay(material['relay'])
            receiver = request.app.state.ecash
            async with asyncio.timeout(60):
                result = await service.backend.accept_scanned_token(
                    material, code, background_recovery=bool(receiver and receiver.clear_available))
            if result.get('accepted') is not True or result.get('amount') != amount:
                raise ValueError()
        except Exception:
            raise HTTPException(409, 'Credit unconfirmed. Retry the same collection.') from None
        transition(service.store, owner, item, 'float-complete', digest=digest, amount=amount)
        return {'confirmed': True, 'amount': amount}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, 'Invalid collection') from None
    finally:
        service.store.release(owner, lease)


@router.post('/float/receipt', include_in_schema=False)
async def receipt(request: Request):
    """Only the opaque ticket plus exact ciphertext digest can check completion."""
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 256:
            raise HTTPException(413)
    try:
        body = json.loads(data)
        ident, digest = body['ticket'], body['digest']
        if not re.fullmatch('[0-9a-f]{32}', ident) or not re.fullmatch('[0-9A-F]{64}', digest):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise HTTPException(400) from None
    custody = request.app.state.wallets.store
    with closing(custody.connect()) as db:
        row = db.execute("SELECT owner FROM wallet_requests WHERE id=? AND state='float-complete'", (ident,)).fetchone()
    if not row:
        return {'confirmed': False}
    item = RequestStore(custody).get(row['owner'], ident)
    return {'confirmed': item['purpose'] == PURPOSE and hmac.compare_digest(item['digest'], digest)}
