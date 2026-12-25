"""Taskwell pilot. All state transitions use the existing cross-worker write lock."""
from contextlib import closing, nullcontext
import hashlib
import json
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool

from app.acorn_connect import (PERMISSIONS, REQUEST_SECONDS, Refused, authenticate,
                               check_wallet, expiry, status)
from app.acorn_connect_routes import PATH, holder
from app.database import DATABASE_ERRORS
from app.record_previews import _qr_svg
from app.sessions import record_key
from app.wallet_routes import checked_form

APP = 'taskwell'
ORIGIN = 'https://taskwell.safebox.dev'
router = APIRouter(include_in_schema=False)


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue(service, owner):
    with closing(service.store.connect()) as db, db:
        wallet = db.execute("SELECT wallet_id FROM wallets WHERE owner=? AND status='active'",
                            (owner,)).fetchone()
        app = db.execute("""SELECT 1 FROM acorn_connect.applications
            WHERE app_id=? AND origin=? AND disabled_at IS NULL""", (APP, ORIGIN)).fetchone()
        if not wallet or not app:
            raise Refused
        check_wallet(db, owner, wallet[0])
        token = secrets.token_hex(32)
        db.execute("""INSERT INTO acorn_connect.invitations(fingerprint,issuer,owner,wallet_id,expires)
                      VALUES(?,?,?,?,?)""",
                   (fingerprint(token), service.issuer, owner, wallet[0], int(time.time()) + REQUEST_SECONDS))
        return f'acorn-connect:1:{service.issuer}:{token}', wallet[0][:16]


def reserve(service, db, data, credential, now):
    invitation = db.execute("""SELECT i.* FROM acorn_connect.invitations i
        WHERE i.fingerprint=? AND i.issuer=? AND i.expires>?
        AND NOT EXISTS (SELECT 1 FROM acorn_connect.invitations newer
                        WHERE newer.owner=i.owner AND newer.seq>i.seq)
        AND NOT EXISTS (SELECT 1 FROM acorn_connect.pairings p WHERE p.invitation=i.seq)""",
        (fingerprint(data['token']), service.issuer, now)).fetchone()
    if not invitation:
        raise Refused
    handle, code = service._request(db, invitation['owner'], invitation['wallet_id'], APP, ORIGIN,
                                    credential, data['account'], PERMISSIONS, data['days'])
    db.execute('INSERT INTO acorn_connect.pairings(id,invitation,session_ref) VALUES(?,?,?)',
               (handle, invitation['seq'], data['session']))
    return dict(state='Pending', code=code, id=handle)


def exchange(service, data, credential):
    action = data['action']
    # Status reads must not compete with payments for the global write lock.
    with closing(service.store.connect()) as db, (nullcontext() if action == 'status' else db):
        authenticate(db, APP, credential, ORIGIN)
        now = int(time.time())
        if action == 'scan':
            return reserve(service, db, data, credential, now)
        rows = db.execute(service.query + """ WHERE r.app_id=? AND r.account_ref=? AND r.issuer=?
            AND p.id IS NOT NULL ORDER BY r.created_at DESC, p.invitation DESC""",
            (APP, data['account'], service.issuer))
        for row in rows:
            state = status(row, now)
            if state not in ('Pending', 'Approved', 'Active'):
                continue
            check_wallet(db, row['owner'], row['wallet_id'])
            if state != 'Active' and row['session_ref'] != data['session']:
                raise Refused
            if action != 'status' and data['id'] != row['id']:
                raise Refused
            if action == 'disconnect':
                if state == 'Pending':
                    db.execute("""INSERT INTO acorn_connect.decisions(id,approved,allowed,decided_at)
                                  VALUES(?,false,'',?)""", (row['id'], now))
                else:
                    db.execute('INSERT INTO acorn_connect.revocations(id,revoked_at) VALUES(?,?)',
                               (row['id'], now))
                return dict(state='Disconnected')
            if action == 'finish':
                if state != 'Approved':
                    raise Refused
                db.execute('INSERT INTO acorn_connect.receipts(id,redeemed_at) VALUES(?,?)', (row['id'], now))
                return dict(state='Active')
            result = dict(state=state, id=row['id'], expires=expiry(row), days=row['days'])
            if state != 'Active':
                result['code'] = row['code']
            if row['approved']:
                result['allowed'] = row['allowed'].split()
            return result
        if action != 'status':
            raise Refused
        return dict(state='Disconnected')


async def limit(request, kind, value, maximum):
    store = request.app.state.store
    key = record_key('pairing', f'{kind}:{value}:{int(time.time()) // 60}')
    try:
        if hasattr(store, 'client'):
            async with store.client.pipeline() as pipe:
                count, _ = await pipe.incr(key).expire(key, 120).execute()
        else:
            count = (await store.get(key) or 0) + 1
            await store.put(key, count, 120)
    except (RedisError, ValueError):
        raise HTTPException(503) from None
    if count > maximum:
        raise HTTPException(429)


@router.post(PATH + '/invite')
async def invitation(request: Request):
    session, owner = await holder(request)
    if request.headers.get('origin') != request.app.state.settings.origin:
        raise HTTPException(403)
    form = await checked_form(request, session)
    if list(form.multi_items()) != [('csrf', session['csrf'])]:
        raise HTTPException(400)
    await limit(request, 'invite', owner, 5)
    try:
        payload, wallet = await run_in_threadpool(issue, request.app.state.acorn_connect, owner)
    except Refused:
        raise HTTPException(409, 'An active wallet and registered Taskwell app are required.') from None
    except DATABASE_ERRORS:
        raise HTTPException(503) from None
    return request.app.state.templates.TemplateResponse(request=request, name='acorn_invitation.html',
        context={**session, 'active_page': 'preferences', 'invitation': payload, 'wallet': wallet,
                 'qr': _qr_svg(payload)})


def unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise Refused
    return data


def validate(data):
    if not isinstance(data, dict):
        raise Refused
    action = data.get('action')
    fields = {'status': set(), 'scan': {'token', 'days'}, 'finish': {'id'}, 'disconnect': {'id'}}
    if (not isinstance(action, str) or action not in fields
            or set(data) != {'action', 'account', 'session'} | fields[action]):
        raise Refused
    for field in set(data) - {'action', 'days'}:
        size = 32 if field == 'id' else 64
        if not isinstance(data[field], str) or not re.fullmatch('[a-f0-9]{%d}' % size, data[field]):
            raise Refused
    if action == 'scan' and (type(data['days']) is not int or data['days'] not in (1, 7, 30)):
        raise Refused


@router.post('/api/acorn-connect/v1/taskwell')
async def backend(request: Request):
    headers = request.headers
    auth = headers.getlist('authorization')
    if (len(auth) != 1 or not re.fullmatch('Bearer [a-f0-9]{64}', auth[0])
            or headers.getlist('origin') != [ORIGIN] or headers.getlist('content-type') != ['application/json']):
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 1024:
            raise HTTPException(413)
    service = request.app.state.acorn_connect
    try:
        data = json.loads(body, object_pairs_hook=unique_fields)
        validate(data)
        await run_in_threadpool(verify_app, service, auth[0][7:])
        await limit(request, 'backend', data['account'], 30)
        result = await run_in_threadpool(exchange, service, data, auth[0][7:])
    except (Refused, ValueError, RecursionError):
        raise HTTPException(403) from None
    except DATABASE_ERRORS:
        raise HTTPException(503) from None
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


def verify_app(service, secret):
    with closing(service.store.connect()) as db:
        authenticate(db, APP, secret, ORIGIN)
