"""Phase 5 is an offline trial only. No network or deployed database required."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import secrets
import socket
import sqlite3

import pytest
from cryptography.fernet import Fernet

from app import db_migrations
from app.custody import CustodyStore, resolve_wallet_owner
from app.nfc_cards import CardStore
from app.pos_store import POSDenied
from trials.bearer import Trial, HOME, START
from test_wallet_bindings import seed, snapshot, bindings, USER, ACTIVE

REF = 'synthetic-issuance-001'


@pytest.fixture
def home(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail('The trial must remain offline')

    monkeypatch.setattr(socket.socket, 'connect', offline)
    monkeypatch.setattr(socket, 'getaddrinfo', offline)
    with closing(Trial()) as trial:
        yield trial


def prepare(home, ref=REF, amount=1000):
    return asyncio.run(home.prepare(ref, amount))


def issue(home, ref=REF, amount=1000):
    tag = prepare(home, ref, amount)
    home.verify(ref, home.writer, tag)
    home.submit(ref)
    home.simulate_delivery(ref)
    home.activate(ref)
    return tag


def test_trial_never_uses_configured_personal_wallets(tmp_path, monkeypatch):
    key = Fernet.generate_key()
    store = CustodyStore(tmp_path, key)
    seed(store)
    db_migrations.upgrade(store.path, tmp_path / 'backup', bindings=True)
    store = CustodyStore(tmp_path, key, explicit_bindings=True)
    before = snapshot(store), bindings(store)
    monkeypatch.setenv('OAKGATE_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('OAKGATE_CUSTODY_KEY', key.decode())
    monkeypatch.setenv('OAKGATE_DATABASE_URL', 'invalid-test-url')
    monkeypatch.setenv('OAKGATE_WALLET_RESOLUTION', 'explicit')
    monkeypatch.setenv('OAKGATE_SERVICE_NSEC', 'invalid-test-secret')
    with closing(Trial()) as trial:
        path = trial.store.path
        assert path != store.path
        tag = issue(trial)
        owner = trial.cards.balance_authority(trial.writer, tag)['owner']
        assert owner.startswith('bearer:') and owner != trial.merchant
        assert store.get(owner) is None
        assert resolve_wallet_owner(store.principal(dict(USER, owner=owner))) == ACTIVE
        with closing(trial.store.connect()) as db:
            for table in ('nfc_login_requests', 'user_preferences', 'lightning_handles'):
                assert db.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 0
    assert not path.exists()
    assert (snapshot(store), bindings(store)) == before


@pytest.mark.parametrize('amount', [0, -1, True, '10', 1.5, START+1])
def test_invalid_approval_never_provisions(home, amount):
    with pytest.raises(POSDenied):
        prepare(home, amount=amount)
    with closing(home.store.connect()) as db:
        assert db.execute('SELECT count(*) FROM wallets').fetchone()[0] == 1


def test_interrupted_setup_reuses_pending_acorn(home, monkeypatch):
    with monkeypatch.context() as patch:
        def interrupted(*args):
            raise TimeoutError
        patch.setattr(home.store, 'acquire', interrupted)
        with pytest.raises(TimeoutError):
            prepare(home)
    with closing(home.store.connect()) as db:
        owner, encrypted = db.execute("SELECT owner,encrypted FROM wallets WHERE status='pending'").fetchone()
        assert owner.startswith('bearer:')
    tag = prepare(home)
    assert prepare(home) == tag
    with pytest.raises(POSDenied):
        prepare(home, amount=999)
    with closing(home.store.connect()) as db:
        assert db.execute('SELECT encrypted FROM wallets WHERE owner=?', (owner,)).fetchone()[0] == encrypted
        assert db.execute('SELECT count(*) FROM nfc_cards').fetchone()[0] == 1


def test_only_confirmed_delivery_activates_card(home):
    tag = prepare(home)
    other = prepare(home, secrets.token_hex(16))
    terminal = home.terminal()
    for action in (lambda: home.submit(REF), lambda: home.verify(REF, terminal, tag),
                   lambda: home.verify(REF, home.writer, other),
                   lambda: home.cards.verify(home.writer, REF, tag)):
        with pytest.raises(POSDenied):
            action()
    home.verify(REF, home.writer, tag)
    home.verify(REF, home.writer, tag)
    with pytest.raises(POSDenied):
        home.balance(home.writer, tag)
    assert home.submit(REF) == 'submitted'
    home.cards = CardStore(home.store, HOME)
    assert home.submit(REF) == 'submitted'
    for action in (home.cancel, home.activate):
        with pytest.raises(POSDenied):
            action(REF)
    with pytest.raises(POSDenied):
        home.balance(home.writer, tag)
    home.simulate_delivery(REF)
    with pytest.raises(POSDenied):
        home.balance(home.writer, tag)
    assert home.activate(REF) == home.activate(REF) == home.submit(REF) == 'active'
    with pytest.raises(POSDenied):
        home.cancel(REF)
    assert home.balance(terminal, tag) == 1000
    with closing(home.store.connect()) as db:
        assert db.execute('SELECT count(*) FROM trial_funding').fetchone()[0] == 1
        assert db.execute('SELECT payload FROM nfc_cards WHERE activated IS NOT NULL').fetchone()[0] is None


def test_cancel_expire_revoke_and_funder_limit(home):
    tag = prepare(home)
    home.verify(REF, home.writer, tag)
    home.cancel(REF)
    with pytest.raises(POSDenied):
        home.submit(REF)
    with pytest.raises(POSDenied):
        prepare(home)
    ref = secrets.token_hex(16)
    active = issue(home, ref, START)
    owner = home.cards.balance_authority(home.writer, active)['owner']
    home.cards.revoke(owner, home.cards.listing(owner)[0]['id'])
    with pytest.raises(POSDenied):
        home.balance(home.writer, active)
    ref = secrets.token_hex(16)
    tag = prepare(home, ref)
    home.verify(ref, home.writer, tag)
    with pytest.raises(POSDenied):
        home.submit(ref)
    with home.transaction() as db:
        db.execute('UPDATE trial_gifts SET expires=0 WHERE id=?', (ref,))
    with pytest.raises(POSDenied):
        home.activate(ref)


def test_two_terminals_share_reservations_and_receipt_retries(home):
    tag = issue(home)
    other = issue(home, secrets.token_hex(16))
    terminals = [home.writer, home.terminal()]
    receipts = [home.receipt(t, 700) for t in terminals]

    def reserve(i):
        try:
            return home.reserve(terminals[i], tag, receipts[i])
        except POSDenied:
            return 'denied'

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, [0, 1]))
    assert sorted(results) == ['denied', 'reserved']
    i = results.index('reserved')
    assert home.balance(home.writer, tag) == 300
    assert reserve(i) == 'reserved'
    with pytest.raises(POSDenied):
        home.reserve(terminals[1-i], tag, receipts[i])
    with pytest.raises(POSDenied):
        home.reserve(terminals[i], other, receipts[i])
    assert home.settle(receipts[i]) == home.settle(receipts[i]) == reserve(i) == 'paid'
    assert home.balance(home.writer, tag) == 300
    assert home.balance(home.writer, other) == 1000


def test_ordinary_verifier_cannot_activate_during_interruption(home, monkeypatch):
    original = home.cards.prepare
    captured = {}

    def interrupt(*args):
        captured.update(original(*args))
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(home.cards, 'prepare', interrupt)
        with pytest.raises(TimeoutError):
            prepare(home)
    tag = captured['payload']
    with pytest.raises(sqlite3.IntegrityError, match='Unconfirmed gift'):
        home.cards.verify(home.writer, REF, tag)
    with pytest.raises(POSDenied):
        home.balance(home.writer, tag)
    assert prepare(home) == tag


def test_expired_issuance_holds_late_delivery_without_resubmission(home):
    tag = prepare(home)
    home.verify(REF, home.writer, tag)
    home.submit(REF)
    with home.transaction() as db:
        db.execute('UPDATE trial_gifts SET expires=0 WHERE id=?', (REF,))
    home.simulate_delivery(REF)
    for operation in (home.submit, home.cancel, home.activate):
        with pytest.raises(POSDenied):
            operation(REF)
    with pytest.raises(POSDenied):
        home.balance(home.writer, tag)
    with closing(home.store.connect()) as db:
        assert db.execute('SELECT sum(received) FROM trial_funding').fetchone()[0] == 1000
