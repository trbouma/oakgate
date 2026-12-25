"""Taskwell-only gateway. The caller never chooses a wallet, relay, kind or collection."""
import asyncio
from contextlib import closing
import json
import re
import threading
import time

from acorn.app_records import AppRecordConflict, AppRecordPending, AppRecordUnavailable
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app import acorn_pairing as pairing
from app.acorn_connect import Refused
from app.database import DATABASE_ERRORS
from app.wallets import WalletInputError

router = APIRouter(include_in_schema=False)
PATH = '/api/acorn-connect/v1/taskwell/records'
REPORT = re.compile(r'report_[0-9]{10}_[a-f0-9]{24}')
FIELDS = {
    'report.list': set(),
    'report.read': {'record'},
    'report.create': {'title', 'markdown'},
    'preferences.read': set(),
    'preferences.create': {'size', 'order'},
    'preferences.update': {'size', 'order', 'version'},
}
# Reserve capacity for login and payments. Never queue a grant behind another write.
SLOTS = threading.BoundedSemaphore(2)


class Busy(Exception):
    pass


def ready(service):
    try:
        with closing(service.store.connect()) as db:
            return db.execute("""SELECT has_table_privilege('acorn_connect.pending_writes','INSERT')
                AND has_table_privilege('acorn_connect.pending_writes','DELETE')
                AND has_table_privilege('acorn_connect.pending_writes','SELECT')
                AND NOT has_table_privilege('acorn_connect.pending_writes','UPDATE,TRUNCATE')""").fetchone()[0]
    except DATABASE_ERRORS:
        return False


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def validate(data):
    if not isinstance(data, dict):
        raise ValueError
    op = data.get('op')
    if (not isinstance(op, str) or op not in FIELDS
            or set(data) != {'account', 'id', 'op'} | FIELDS[op]
            or not isinstance(data['account'], str) or not re.fullmatch('[a-f0-9]{64}', data['account'])
            or not isinstance(data['id'], str) or not re.fullmatch('[a-f0-9]{32}', data['id'])):
        raise ValueError
    if op == 'report.read' and (not isinstance(data['record'], str) or not REPORT.fullmatch(data['record'])):
        raise ValueError
    if 'size' in data and (data['size'] not in ('normal', 'large') or data['order'] not in ('newest','oldest')):
        raise ValueError
    if 'version' in data and (type(data['version']) is not int or not 1 <= data['version'] <= 128):
        raise ValueError
    if op == 'report.create':
        if not all(isinstance(data[k], str) and data[k].strip() for k in ('title', 'markdown')):
            raise ValueError
        raw = canonical(dict(title=data['title'], markdown=data['markdown'], created_at=9999999999))
        if (len(data['title']) > 240 or len(raw.encode()) > 16384 or
                re.search(r'nsec1|cashu[ab]|-----BEGIN .*PRIVATE KEY|authorization:\s*bearer|'
                          r'\bsk-[a-z0-9_-]{16,}|acorn-connect:1:|"(?:proofs|mnemonic|private_key|'
                          r'payment_journal|access_token|refresh_token)"\s*:', data['title']+'\n'+data['markdown'], re.I)):
            raise ValueError


def target(service, data, credential):
    with closing(service.store.connect()) as db:
        return service.authorized_target(db, pairing.APP, pairing.ORIGIN, credential,
                                         data['account'], data['id'], data['op'], paired=True)


def clear_marker(store, scope, key):
    with closing(store.connect()) as db, db:
        db.execute('DELETE FROM acorn_connect.pending_writes WHERE collection=? AND request_key=?',
                   (scope, key))


async def save(service, records, data, scope, check):
    # A retry after reconnection uses the same identity even if the grant ID changed.
    key = pairing.fingerprint(canonical([scope, {k:v for k,v in data.items() if k != 'id'}]))
    with closing(service.store.connect()) as db:
        marker = db.execute('SELECT * FROM acorn_connect.pending_writes WHERE collection=?',
                            (scope,)).fetchone()
    if marker and marker['request_key'] != key:
        prior = marker['request_key']
        if not await records.receipt(prior):
            raise AppRecordPending
        clear_marker(service.store, scope, prior)
        marker = None
    receipt = await records.receipt(key)
    if receipt:
        if marker:
            clear_marker(service.store, scope, key)
        return receipt
    started = marker['started_at'] if marker else int(time.time())
    if not marker:
        with closing(service.store.connect()) as db, db:
            db.execute("""INSERT INTO acorn_connect.pending_writes(collection,request_key,started_at)
                          VALUES(?,?,?)""", (scope, key, started))
    try:
        check()
        if data['op'] == 'report.create':
            payload = dict(title=data['title'], markdown=data['markdown'], created_at=started)
            receipt = await records.put(f'report_{started}_{key[:24]}', payload,
                                        record_type='report', idempotency_key=key)
        else:
            prefs = dict(size=data['size'], order=data['order'])
            if data['op'] == 'preferences.create':
                receipt = await records.put('settings', prefs, record_type='preferences', idempotency_key=key)
            else:
                receipt = await records.update('settings', prefs, expected_version=data['version'],
                                               idempotency_key=key)
    except (ValueError, Refused, AppRecordUnavailable):
        # Only a known pre-publication failure can abandon a new reservation.
        if not marker:
            clear_marker(service.store, scope, key)
        raise
    clear_marker(service.store, scope, key)
    return receipt


async def perform(service, wallets, data, credential):
    owner, collection = target(service, data, credential)

    def check():
        if target(service, data, credential) != (owner, collection):
            raise Refused

    records = wallets.application_records(owner, collection)
    op = data['op']
    if op == 'report.list':
        result = {'reports': [r['record_id'] for r in await records.list()
                              if r['record_type'] == 'report' and REPORT.fullmatch(r['record_id'])]}
    elif op.endswith('.read'):
        record = await records.get(data.get('record', 'settings'))
        if record and record['record_type'] != op.split('.')[0]:
            raise Refused
        if record:
            payload = record['payload']
            if op == 'preferences.read':
                if set(payload) != {'size','order'}:
                    raise Refused
            elif set(payload) != {'title','markdown','created_at'}:
                raise Refused
        result = {'record': record}
    else:
        scope = pairing.fingerprint(canonical([collection.wallet_id, collection.app_id, collection.account_ref]))
        # Transaction lock on a dedicated connection. No wallet-wide lock during relay I/O.
        with closing(service.store.connect()) as lock:
            if not lock.execute('SELECT pg_try_advisory_xact_lock(?,?)',
                                (0x41434F52, int(scope[:7], 16))).fetchone()[0]:
                raise Busy
            check()
            result = await save(service, records, data, scope, check)
    check()
    return result


def run(service, wallets, data, credential):
    if not SLOTS.acquire(blocking=False):
        raise Busy
    try:
        return asyncio.run(asyncio.wait_for(perform(service, wallets, data, credential), 18))
    finally:
        SLOTS.release()


@router.post(PATH)
async def gateway(request: Request):
    headers = request.headers
    auth = headers.getlist('authorization')
    if (len(auth) != 1 or not re.fullmatch('Bearer [a-f0-9]{64}', auth[0])
            or headers.getlist('origin') != [pairing.ORIGIN]
            or headers.getlist('content-type') != ['application/json']):
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 20480:
            raise HTTPException(413)
    service = request.app.state.acorn_connect
    try:
        data = json.loads(body, object_pairs_hook=pairing.unique_fields)
        validate(data)
        await run_in_threadpool(pairing.verify_app, service, auth[0][7:])
        await pairing.limit(request, 'records', data['account'], 40)
        result = await run_in_threadpool(run, service, request.app.state.wallets, data, auth[0][7:])
    except HTTPException:
        raise
    except (Refused, WalletInputError):
        raise HTTPException(403) from None
    except AppRecordConflict:
        raise HTTPException(409) from None
    except (ValueError, RecursionError):
        raise HTTPException(400) from None
    except Busy:
        raise HTTPException(429) from None
    except (AppRecordPending, TimeoutError):
        return JSONResponse({'pending': True}, status_code=202, headers={'Cache-Control':'no-store'})
    except Exception:
        # Never expose provider, storage or custody errors or echo report contents.
        raise HTTPException(503) from None
    return JSONResponse(result, headers={'Cache-Control':'no-store'})
