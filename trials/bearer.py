"""Offline Phase 5 exercise. No server routes, real money, relay or physical tag."""
import asyncio
import base64
import hashlib
import secrets
import time
from contextlib import closing, contextmanager
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet

from app.custody import CustodyStore, identity_key
from app.identity import ServiceIdentity
from app.nfc_cards import CardStore, PAIR_TTL
from app.pos_store import POSDenied, POSStore
from app.wallets import AcornBackend

HOME = 'https://bearer.invalid'
START = 10_000
SCHEMA = """
CREATE TABLE trial_gifts (
    id TEXT PRIMARY KEY, owner TEXT UNIQUE NOT NULL, terminal TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 10000),
    state TEXT NOT NULL, expires REAL NOT NULL, card TEXT UNIQUE);
CREATE TABLE trial_funding (
    gift TEXT PRIMARY KEY, amount INTEGER NOT NULL, received INTEGER NOT NULL DEFAULT 0);
CREATE TABLE trial_receipts (
    id TEXT PRIMARY KEY, terminal TEXT NOT NULL, amount INTEGER NOT NULL,
    gift TEXT, settled INTEGER NOT NULL DEFAULT 0);
-- Guard even the interval between the normal encoder committing a prepared
-- card and the trial recording its ID. The ordinary verifier activates on read.
CREATE TRIGGER trial_activation_guard BEFORE UPDATE OF activated ON nfc_cards
WHEN OLD.activated IS NULL AND NEW.activated IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM trial_gifts g JOIN trial_funding f ON f.gift=g.id
    WHERE g.owner=NEW.owner AND g.card=NEW.id AND g.terminal=NEW.terminal
    AND g.state='submitted' AND f.amount=g.amount AND f.received=g.amount
    AND NEW.revoked IS NULL)
BEGIN SELECT RAISE(ABORT, 'Unconfirmed gift'); END;
"""


def require(ok):
    if not ok:
        raise POSDenied('Trial operation refused')


def amount_ok(value):
    return type(value) is int and 0 < value <= START


class Trial:
    """One synthetic funder and one merchant. Always allocate a fresh home."""

    def __init__(self):
        self.directory = TemporaryDirectory(prefix='oakgate-bearer-')
        self.store = CustodyStore(self.directory.name, Fernet.generate_key())
        ServiceIdentity(self.store, secrets.token_hex(32))
        self.cards = CardStore(self.store, HOME)
        self.pos = POSStore(self.store, 'https://pos.invalid')
        self.merchant = identity_key({'iss': HOME, 'sub': 'merchant'})
        self.store.insert(self.merchant, {'npub': 'test-merchant'}, 'active')
        self.writer = self.terminal()
        with closing(self.store.connect()) as db:
            db.executescript(SCHEMA)

    def close(self):
        self.store.database.close()
        self.directory.cleanup()

    def terminal(self):
        return self.pos.provision(self.merchant, 'Synthetic checkout').split('.')[1]

    @contextmanager
    def transaction(self):
        with closing(self.store.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def gift(self, db, ref):
        row = db.execute('SELECT * FROM trial_gifts WHERE id=?', (ref,)).fetchone()
        require(row and row['terminal'] == self.writer and row['state'] != 'cancelled')
        if row['state'] != 'active':
            require(row['expires'] > time.time())
        return row

    async def prepare(self, ref, amount):
        """The caller simulates approval of exactly this amount, with zero fees."""
        require(amount_ok(amount) and isinstance(ref, str) and 16 <= len(ref) <= 80)
        with self.transaction() as db:
            if not db.execute('SELECT 1 FROM trial_gifts WHERE id=?', (ref,)).fetchone():
                candidate = 'bearer:' + secrets.token_hex(32)
                require(not db.execute('SELECT 1 FROM wallets WHERE owner=?', (candidate,)).fetchone())
                db.execute("""INSERT INTO trial_gifts VALUES(?,?,?,?,'pending',?,NULL)""",
                           (ref, candidate, self.writer, amount, time.time()+PAIR_TTL))
            gift = self.gift(db, ref)
            require(gift['amount'] == amount and gift['state'] in ('pending', 'prepared'))
            if gift['state'] == 'prepared':
                return self._payload(db, gift['card'])
        owner = gift['owner']
        if self.store.get(owner) is None:
            material = await AcornBackend('https://mint.invalid').prepare('wss://relay.invalid')
            self.store.insert(owner, material, 'pending')
        # Stand in for a successful relay initialization. No public handle or login.
        token = self.store.acquire(owner)
        self.store.release(owner, token, active=True)
        with self.transaction() as db:
            require(self.gift(db, ref)['state'] == 'pending')
            wallet = POSStore._wallet(db, owner)
            db.execute("""INSERT INTO nfc_pairings
                (id,terminal,request_key,verifier,created,expires,state,owner,wallet_id)
                VALUES(?,?,?,?,?,?,'approved',?,?) ON CONFLICT(terminal,request_key) DO NOTHING""",
                (secrets.token_hex(16), self.writer, ref, secrets.token_hex(32),
                 time.time(), gift['expires'], owner, wallet))
        # Reuse OakGate's real OGC2 encoder in this private database only.
        card = self.cards.prepare(self.writer, ref)
        with self.transaction() as db:
            require(self.gift(db, ref)['state'] == 'pending')
            changed = db.execute("""UPDATE nfc_pairings SET state='gift'
                WHERE terminal=? AND request_key=? AND owner=? AND state='prepared' AND card_id=?""",
                (self.writer, ref, owner, card['card_id'])).rowcount
            require(changed == 1)
            db.execute("UPDATE trial_gifts SET state='prepared',card=? WHERE id=?", (card['card_id'], ref))
        return card['payload']

    def _payload(self, db, card):
        row = db.execute('SELECT payload FROM nfc_cards WHERE id=? AND revoked IS NULL', (card,)).fetchone()
        require(row and row['payload'])
        return base64.b64encode(self.store.cipher.decrypt(row['payload'])).decode()

    def verify(self, ref, terminal, payload):
        raw, ident, _ = self.cards._decode(payload)
        with self.transaction() as db:
            self.cards._terminal(db, terminal)
            gift = self.gift(db, ref)
            require(terminal == gift['terminal'] and gift['state'] in ('prepared', 'verified'))
            require(ident == gift['card'])
            changed = db.execute("""UPDATE nfc_cards SET payload=NULL WHERE id=? AND owner=?
                AND payload_hash=? AND activated IS NULL AND revoked IS NULL""",
                (ident, gift['owner'], hashlib.sha256(raw).hexdigest())).rowcount
            require(changed == 1)
            db.execute("UPDATE trial_gifts SET state='verified' WHERE id=?", (ref,))

    def cancel(self, ref):
        with self.transaction() as db:
            gift = self.gift(db, ref)
            require(gift['state'] in ('pending', 'prepared', 'verified'))
            db.execute("UPDATE trial_gifts SET state='cancelled' WHERE id=?", (ref,))
            db.execute('UPDATE nfc_cards SET payload=NULL,revoked=? WHERE id=?', (time.time(), gift['card']))

    def submit(self, ref):
        """One irreversible simulated debit. A timeout never authorizes a second."""
        with self.transaction() as db:
            gift = self.gift(db, ref)
            if gift['state'] in ('submitted', 'active'):
                return gift['state']
            require(gift['state'] == 'verified')
            self.cards._terminal(db, gift['terminal'])
            require(db.execute("""SELECT 1 FROM nfc_cards WHERE id=? AND owner=?
                AND activated IS NULL AND revoked IS NULL AND expires>?""",
                (gift['card'], gift['owner'], time.time())).fetchone())
            spent = db.execute('SELECT coalesce(sum(amount),0) FROM trial_funding').fetchone()[0]
            require(spent + gift['amount'] <= START)
            db.execute('INSERT INTO trial_funding(gift,amount) VALUES(?,?)', (ref, gift['amount']))
            db.execute("UPDATE trial_gifts SET state='submitted' WHERE id=?", (ref,))
            return 'submitted'

    def simulate_delivery(self, ref):
        # Only the synthetic receiving side calls this, never the writer.
        with self.transaction() as db:
            require(db.execute('UPDATE trial_funding SET received=amount WHERE gift=?', (ref,)).rowcount)

    def activate(self, ref):
        with self.transaction() as db:
            gift = self.gift(db, ref)
            if gift['state'] == 'active':
                return 'active'
            require(gift['state'] == 'submitted')
            self.cards._terminal(db, gift['terminal'])
            require(db.execute('SELECT 1 FROM trial_funding WHERE gift=? AND received=?',
                               (ref, gift['amount'])).fetchone())
            now = int(time.time())
            require(db.execute("""UPDATE nfc_cards SET activated=? WHERE id=? AND owner=?
                AND activated IS NULL AND revoked IS NULL AND expires>?""",
                (now, gift['card'], gift['owner'], now)).rowcount == 1)
            db.execute("UPDATE trial_gifts SET state='active' WHERE id=?", (ref,))
            return 'active'

    def receipt(self, terminal, amount):
        require(amount_ok(amount))
        ident = secrets.token_hex(16)
        with self.transaction() as db:
            self.cards._terminal(db, terminal)
            db.execute('INSERT INTO trial_receipts(id,terminal,amount) VALUES(?,?,?)', (ident, terminal, amount))
        return ident

    def _available(self, db, terminal, payload):
        # Check the existing card authority inside the serialized trial operation.
        self.cards._terminal(db, terminal)
        raw, ident, _ = self.cards._decode(payload)
        gift = db.execute("""SELECT g.* FROM trial_gifts g JOIN nfc_cards c ON g.card=c.id
            AND g.owner=c.owner WHERE c.id=? AND g.state='active' AND c.revoked IS NULL
            AND c.activated IS NOT NULL AND c.expires>? AND c.payload_hash=?""",
            (ident, time.time(), hashlib.sha256(raw).hexdigest())).fetchone()
        require(gift)
        held = db.execute('SELECT coalesce(sum(amount),0) FROM trial_receipts WHERE gift=?',
                          (gift['id'],)).fetchone()[0]
        return gift['id'], gift['amount'] - held

    def balance(self, terminal, payload):
        self.cards.balance_authority(terminal, payload)
        with self.transaction() as db:
            return self._available(db, terminal, payload)[1]

    def reserve(self, terminal, payload, receipt):
        self.cards.balance_authority(terminal, payload)
        with self.transaction() as db:
            ref, available = self._available(db, terminal, payload)
            row = db.execute('SELECT * FROM trial_receipts WHERE id=? AND terminal=?',
                             (receipt, terminal)).fetchone()
            require(row)
            if row['gift'] is not None:
                require(row['gift'] == ref)
                return 'paid' if row['settled'] else 'reserved'
            require(row['amount'] <= available)
            db.execute('UPDATE trial_receipts SET gift=? WHERE id=?', (ref, receipt))
            return 'reserved'

    def settle(self, receipt):
        with self.transaction() as db:
            require(db.execute('UPDATE trial_receipts SET settled=1 WHERE id=? AND gift IS NOT NULL',
                               (receipt,)).rowcount)
            return 'paid'


async def demo():
    with closing(Trial()) as home:
        ref = secrets.token_hex(16)
        tag = await home.prepare(ref, 1000)
        home.verify(ref, home.writer, tag)
        home.submit(ref)
        home.simulate_delivery(ref)
        home.activate(ref)
        print('Synthetic gift activated:', home.balance(home.writer, tag), 'test sats')
        receipt = home.receipt(home.writer, 250)
        home.reserve(home.writer, tag, receipt)
        home.settle(receipt)
        print('After simulated payment:', home.balance(home.writer, tag), 'test sats')


if __name__ == '__main__':
    asyncio.run(demo())
