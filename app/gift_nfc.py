"""Android gift issuance with separately gated funding and activation."""
import base64
from contextlib import closing
from hashlib import sha256
import json
import os
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.auth import cookie_name, current_session
from app.custody import identity_key, resolve_wallet_owner
from app.database import StorageError
from app.gift_provisioning import asset_key, parse_plan, require
from app.gift_storage import _draft, _open
from app.wallet_routes import checked_form

router = APIRouter(prefix='/account/cards/gifts', include_in_schema=False)
TTL = 60


def enabled(app, fingerprint):
    service = app.state.gift_provisioning
    if (os.getenv('OAKGATE_GIFT_NFC', '').lower() != 'true' or not service
            or app.state.settings.origin != 'https://oakgate.safebox.dev'
            or not re.fullmatch(r'(?:[0-9A-F]{2}:){31}[0-9A-F]{2}', fingerprint)
            or service.store.database.engine is None or not service.store.database.has_gift_storage):
        return False
    # Never expose preparation via the pilot unless its separate storage is installed.
    try:
        with closing(service.store.connect()) as db:
            return bool(db.execute("""SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='gift_nfc' AND c.relname='issuance' AND c.relkind='r'
                AND has_schema_privilege(n.oid,'USAGE') AND has_table_privilege(c.oid,'SELECT')
                AND has_table_privilege(c.oid,'INSERT') AND has_any_column_privilege(c.oid,'UPDATE')"""
            ).fetchone())
    except StorageError:
        return False


async def _session(request):
    session = await current_session(request)
    require(session, 401)
    account = identity_key(session['user'])
    require(resolve_wallet_owner(session['user']) == account, 403)
    return session, account


def _list(service, account, funding=False):
    with closing(service.store.connect()) as db:
        rows = db.execute("""SELECT p.id, i.generation, i.verified_at, l.return_days, l.deadline
            FROM bearer_provisions p LEFT JOIN gift_nfc.issuance i ON i.provision=p.id
            LEFT JOIN gift_lifecycle l ON l.provision=p.id
            WHERE p.funder=? AND p.initialized_at IS NOT NULL
            AND (l.provision IS NULL OR (? AND l.disposition IS NULL))
            ORDER BY p.created_at DESC,p.id""", (account, funding))
        return [dict(id=row['id'], generation=row['generation'] or 0,
                     verified=row['verified_at'] is not None,
                     days=row['return_days'], deadline=row['deadline'],
                     assets=_draft(service, db, account, row['id'])[1]) for row in rows]


@router.get('')
async def page(request: Request):
    session, account = await _session(request)
    funding = request.app.state.gift_funding_enabled
    gifts = await run_in_threadpool(_list, request.app.state.gift_provisioning, account, funding)
    limits = parse_plan(os.environ['OAKGATE_GIFT_LIMITS'])
    return request.app.state.templates.TemplateResponse(request=request, name='gift_nfc.html',
        context={**session, 'active_page': 'preferences', 'gifts': gifts, 'limits': limits, 'funding': funding})


@router.post('/prepare')
async def prepare(request: Request):
    require(request.headers.get('origin') == request.app.state.settings.origin, 403)
    return await request.app.state.gift_provisioning.prepare(request)


def _challenge(account, session_id, ident, generation, purpose, token):
    return sha256(json.dumps(['gift-nfc-v1', account, session_id, ident, generation,
                              purpose, token]).encode()).hexdigest()


def _transact(service, account, session_id, action, form):
    store = service.store
    ident, purpose = form['gift'], form['purpose']
    require(re.fullmatch('[0-9a-f]{32}', ident) and purpose in ('write', 'verify', 'replace'))
    require(re.fullmatch('0|[1-9][0-9]{0,17}', form['generation']))
    generation = int(form['generation'])
    with closing(store.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        try:
            draft, assets = _draft(service, db, account, ident)
        except ValueError:
            raise HTTPException(409, 'Gift unavailable') from None
        require(all(item['amount'] <= service.limits.get(asset_key(item), 0) for item in assets), 409)
        require(not db.execute('SELECT 1 FROM gift_lifecycle WHERE provision=?', (ident,)).fetchone(), 409)
        row = db.execute('SELECT * FROM gift_nfc.issuance WHERE provision=?', (ident,)).fetchone()
        require(generation == (row['generation'] if row else 0), 409)
        require(not row or (row['origin_wallet'] == draft['origin_wallet']
                            and row['verified_at'] is None), 409)
        now = int(time.time())
        if action == 'begin':
            require((not row and purpose == 'write') or (row and purpose in ('replace', 'verify')), 409)
            if purpose != 'verify':
                generation += 1
                # Separate domain and MIME. No personal card parser accepts these bytes.
                raw = b'OGG1' + secrets.token_bytes(96)
                payload = base64.b64encode(raw).decode()
                sealed = store.seal(f'gift-nfc:{ident}:{generation}', payload)
                digest = sha256(raw).hexdigest()
                db.execute("""INSERT INTO gift_nfc.issuance
                    (provision,origin_wallet,generation,encrypted_credential,fingerprint,issued_at)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(provision) DO UPDATE SET
                    generation=excluded.generation,encrypted_credential=excluded.encrypted_credential,
                    fingerprint=excluded.fingerprint,issued_at=excluded.issued_at""",
                    (ident, draft['origin_wallet'], generation, sealed, digest, now))
            else:
                # A retry supplies only a fingerprint. The tag must supply the credential.
                payload = base64.b64encode(bytes.fromhex(row['fingerprint'])).decode()
            token = secrets.token_urlsafe(32)
            challenge = _challenge(account, session_id, ident, generation, purpose, token)
            db.execute('UPDATE gift_nfc.issuance SET challenge=?,expires=? WHERE provision=?',
                       (challenge, now + TTL, ident))
            return dict(payload=payload, token=token, generation=generation)
        require(row and row['challenge'] and row['expires'] > now, 409)
        expected = _challenge(account, session_id, ident, generation, purpose, form['token'])
        require(secrets.compare_digest(row['challenge'], expected), 403)
        credential = _open(store, f'gift-nfc:{ident}:{generation}', row['encrypted_credential'])
        matches = (action == 'finish' and secrets.compare_digest(credential.encode(), form['payload'].encode())
                   and sha256(base64.b64decode(credential, validate=True)).hexdigest() == row['fingerprint'])
        # Commit consumption on mismatch as well as success. Never call the POS verifier.
        db.execute('UPDATE gift_nfc.issuance SET challenge=NULL,expires=NULL,verified_at=? WHERE provision=?',
                   (now if matches else None, ident))
    require(action == 'cancel' or matches, 409)
    return {'state': 'verified_inactive' if matches else 'cancelled'}


@router.post('/{action}')
async def command(request: Request, action: str):
    funding = action in ('review', 'fund') and request.app.state.gift_funding_enabled
    require(funding or action in ('begin', 'finish', 'cancel'), 404)
    session, account = await _session(request)
    require(request.headers.get('origin') == request.app.state.settings.origin, 403)
    form = await checked_form(request, session, max_bytes=2048)
    if funding:
        from app import gift_activation
        return await gift_activation.command(request.app.state.gift_provisioning, request.app.state.store,
            account, request.cookies[cookie_name(request, 'session')], action, form)
    fields = {'csrf', 'gift', 'generation', 'purpose'}
    if action != 'begin':
        fields.add('token')
    if action == 'finish':
        fields.add('payload')
    require(set(form) == fields and len(form.multi_items()) == len(fields))
    return await run_in_threadpool(_transact, request.app.state.gift_provisioning, account,
        request.cookies[cookie_name(request, 'session')], action, dict(form))
