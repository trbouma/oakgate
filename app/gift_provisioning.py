"""Phase 5C. Prepare a private Acorn. No card, funding, claim or POS API."""
import asyncio
from contextlib import closing
import hashlib
import json
import os
import re
import secrets
import time

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.auth import current_session
from app.clear_balances import asset_id, balance_rows, metadata_url, payment_assets
from app.custody import binding_owner, identity_key, resolve_wallet_owner
from app.wallet_routes import checked_form


def require(condition, status=400):
    if not condition:
        raise HTTPException(status, 'Gift preparation unavailable')


def asset_key(item):
    if item['asset'] == 'cash':
        return 'cash:sat'
    return 'clear:' + asset_id(item['mint'], item['unit'])


def _unique_fields(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs))
    return fields


def parse_plan(raw):
    """Canonicalize the requested amounts or the operator's per-asset limits."""
    require(isinstance(raw, str) and 0 < len(raw) <= 8192)
    try:
        items = json.loads(raw, object_pairs_hook=_unique_fields)
        require(isinstance(items, list) and 1 <= len(items) <= 16)
        result = {}
        for item in items:
            require(isinstance(item, dict))
            amount = item.get('amount')
            require(type(amount) is int and 0 < amount < 2**63)
            if item.get('asset') == 'cash':
                require(set(item) == {'asset', 'amount'})
            else:
                require(item.get('asset') == 'clear' and set(item) == {'asset', 'amount', 'unit', 'mint'})
                mint, unit = item['mint'], item['unit']
                require(isinstance(mint, str) and mint.isprintable() and mint == mint.strip())
                require(isinstance(unit, str) and unit.isprintable() and unit == unit.strip() and 0 < len(unit) <= 128)
                metadata_url(mint)
                item['mint'] = mint.rstrip('/')
            key = asset_key(item)
            require(key not in result)
            result[key] = item
        return [result[key] for key in sorted(result)]
    except (ValueError, RecursionError):
        raise HTTPException(400, 'Invalid gift amounts') from None


def configured_provisioner(wallets):
    """No public route until Android can verify the native write capability."""
    if os.getenv('OAKGATE_GIFT_PREPARATION', 'false').lower() != 'true':
        return None
    if not wallets or not wallets.store.explicit_bindings or not wallets.store.database.has_provisioning:
        return None
    try:
        return GiftProvisioner(wallets, parse_plan(os.getenv('OAKGATE_GIFT_LIMITS', '')))
    except HTTPException:
        return None


class GiftProvisioner:
    def __init__(self, wallets, limits):
        self.wallets = wallets
        self.store = wallets.store
        self.limits = {asset_key(row): row['amount'] for row in limits}

    async def prepare(self, request):
        """Internal wallet action. Never accept authority or a destination from the form."""
        require(request.app.state.wallets is self.wallets and self.store is self.wallets.store, 403)
        require(request.app.state.gift_provisioning is self and self.store.explicit_bindings
                and self.store.database.has_provisioning, 403)
        session = await current_session(request)
        require(session, 401)
        form = await checked_form(request, session)
        require(set(form) == {'csrf', 'request_key', 'assets'} and len(form.multi_items()) == 3)
        key = form['request_key']
        require(re.fullmatch('[a-zA-Z0-9_-]{16,80}', key))
        plan = parse_plan(form['assets'])
        require(all(item['amount'] <= self.limits.get(asset_key(item), 0) for item in plan))
        account = identity_key(session['user'])
        require(resolve_wallet_owner(session['user']) == account, 403)
        try:
            return await self._prepare(account, key, plan)
        except HTTPException:
            raise
        except Exception:
            # Never expose adapter exceptions, custody data or database parameters.
            raise HTTPException(503, 'Gift preparation interrupted. Retry the same request.') from None

    async def _check_balances(self, account, plan):
        record = await run_in_threadpool(self.store.get, account)
        require(record and record['status'] == 'active', 403)
        material = record['material']
        self.wallets.relay(material['relay'])
        balances = {}
        if any(item['asset'] == 'cash' for item in plan):
            balances['cash:sat'] = await self.wallets.balance(material)
        if any(item['asset'] == 'clear' for item in plan):
            # Use Acorn's exact issuer and unit, never display labels or a client URL.
            raw = await asyncio.wait_for(self.wallets.backend.clear_balances(material), 40)
            for row in payment_assets(balance_rows(raw)):
                balances['clear:' + row['id']] = row['amount']
        for item in plan:
            available = balances.get(asset_key(item))
            require(type(available) is int and available >= item['amount'], 409)

    def _lookup(self, db, account, key, plan):
        require(binding_owner(db, account) == account and db.execute(
            "SELECT 1 FROM wallets WHERE owner=? AND status='active'", (account,)).fetchone(), 403)
        row = db.execute("""SELECT p.*,m.owner AS marker,w.status,b.account_key
            FROM bearer_provisions p LEFT JOIN bearer_wallets m ON m.owner=p.owner
            LEFT JOIN wallets w ON w.owner=p.owner LEFT JOIN wallet_bindings b ON b.owner=p.owner
            WHERE p.funder=? AND p.request_key=?""", (account, key)).fetchone()
        if row is not None:
            require(row['marker'] and re.fullmatch('bearer:[0-9a-f]{64}', row['owner'])
                    and row['status'] == 'pending' and row['account_key'] is None, 409)
            saved = json.loads(self.store.cipher.decrypt(row['encrypted_plan']))
            require(saved == {'owner': row['owner'], 'material': [account, key, plan]}, 409)
        return row

    def _reserve(self, account, key, plan, material=None):
        # Only local storage under the write lock. Relay work happens after commit.
        with closing(self.store.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = self._lookup(db, account, key, plan)
            now = time.time()
            if row is None:
                if material is None:
                    return None
                owner = 'bearer:' + secrets.token_hex(32)
                ident = secrets.token_hex(16)
                wallet_id = hashlib.sha256(material['npub'].encode()).hexdigest()
                db.execute("""INSERT INTO wallets(owner,wallet_id,encrypted,status)
                              VALUES(?,?,?,'pending')""",
                           (owner, wallet_id, self.store.seal(owner, material)))
                db.execute('INSERT INTO bearer_wallets(owner,created_at) VALUES(?,?)', (owner, int(now)))
                db.execute("""INSERT INTO bearer_provisions
                    (id,owner,funder,request_key,encrypted_plan,created_at) VALUES(?,?,?,?,?,?)""",
                    (ident, owner, account, key, self.store.seal(owner, [account, key, plan]), int(now)))
            else:
                owner, ident = row['owner'], row['id']
                if row['initialized_at'] is not None:
                    return ident, owner, None
            token = secrets.token_hex(24)
            require(db.execute("""UPDATE wallets SET lease=?,lease_until=?
                WHERE owner=? AND status='pending' AND lease_until<?""",
                (token, now + 90, owner, now)).rowcount == 1, 409)
            return ident, owner, token

    def _finish(self, account, key, plan, owner, token, success):
        with closing(self.store.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            now = time.time()
            require(db.execute("""UPDATE wallets SET lease=NULL,lease_until=0
                WHERE owner=? AND lease=? AND lease_until>? AND status='pending'""",
                (owner, token, now)).rowcount == 1, 409)
            if success:
                row = self._lookup(db, account, key, plan)
                require(row and row['owner'] == owner, 409)
                require(db.execute("""UPDATE bearer_provisions SET initialized_at=?
                    WHERE owner=? AND initialized_at IS NULL""", (int(now), owner)).rowcount == 1, 409)

    async def _prepare(self, account, key, plan):
        reservation = await run_in_threadpool(self._reserve, account, key, plan)
        if reservation is None:
            await self._check_balances(account, plan)
            material = await asyncio.wait_for(self.wallets.backend.prepare(self.wallets.default_relay), 40)
            reservation = await run_in_threadpool(self._reserve, account, key, plan, material)
        ident, owner, token = reservation
        if token:
            success = False
            try:
                record = await run_in_threadpool(self.store.get, owner)
                require(record and record['status'] == 'pending', 409)
                self.wallets.relay(record['material']['relay'])
                cash = await asyncio.wait_for(self.wallets.backend.initialize(record['material']), 40)
                require(type(cash) is int and cash == 0, 409)
                success = True
            finally:
                await run_in_threadpool(self._finish, account, key, plan, owner, token, success)
        return {'id': ident, 'state': 'initialized', 'assets': plan}
