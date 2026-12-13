import asyncio
import hashlib
import json
import os

import pytest
from jinja2 import Environment, FileSystemLoader
from stroma import Event, Keys, sign_pq_event
from stroma.pq import PQBackend

from app import openetr
from app.openetr_witnesses import CLASSICAL, verify_receipt
from test_openetr import DIGEST


def sign(fields, backend=None):
    if backend:
        pair = backend.generate_signing_keypair()
        return sign_pq_event(fields, public_key=pair.public_key.hex(),
                             secret_key=pair.secret_key, backend=backend)
    event = Event(**fields)
    event.sign(Keys(priv_k='11' * 32))
    return event.data()


def legacy_sign(fields, backend):
    keys = Keys(priv_k='11' * 32)
    if backend:
        pair = backend.generate_signing_keypair()
        public = pair.public_key.hex()
        if backend.algorithm != 'ML-DSA-44':
            fields['tags'].append(['alg', backend.algorithm])
    else:
        public = keys.public_key_hex()
    event = Event(pub_key=public, **fields)
    message = bytes.fromhex(event.calculate_id())
    event.sig = (backend.sign(message, pair.secret_key, context=b'') if backend
                 else keys.private_key.sign_schnorr(message)).hex()
    return event.data()


def fixture(version=3, subject_backend=None, receipt_backend=None, mode='system', legacy=False):
    issue = legacy_sign if legacy else sign
    subject = issue(dict(kind=1415, content='subject', tags=[['o', DIGEST], ['action', 'issue']], created_at=100), subject_backend)
    service = Keys(priv_k='11' * 32).public_key_hex()
    profile = lambda backend: f'nostr-{backend.algorithm.lower()}-event-id-v1' if backend else CLASSICAL
    body = dict(schema='org.spurline.observation-receipt', schema_version=version,
                subject_profile=profile(subject_backend), event_id=subject['id'],
                signed_event_digest=hashlib.sha256(b'spurline.observed-signed-event.v1\x00' +
                    bytes.fromhex(subject['id']) + bytes.fromhex(subject['sig'])).hexdigest(),
                observed_at_ms=101000, issued_at_ms=102000,
                clock_uncertainty_ms=10 if mode == 'bounded' else None,
                validation='event-id-and-signature', observation_mode='live',
                witness_policy_digest='a' * 64, authorization_event_id='b' * 64)
    if version in (2, 3):
        body.update(clock_accuracy='unspecified', clock_basis='system-clock' if version == 3 else 'ntp-synchronized-system-clock')
    if version in (4, 5):
        body.update(receipt_profile=profile(receipt_backend), witness_service_pubkey=service, clock_mode=mode)
    tags = [['e', subject['id']], ['p', subject['pubkey']], ['k', '1415'],
            ['t', f'spurline-observation-receipt-v{version}']]
    if subject_backend and not legacy:
        tags[1][1] = subject_backend.algorithm + '~' + subject['pubkey']
    if version == 5 and legacy:
        tags.append(['alg', 'schnorr'])
    return issue(dict(kind=1418, created_at=102, tags=tags,
                     content=json.dumps(body, sort_keys=True, separators=(',', ':'))), receipt_backend), subject


@pytest.mark.parametrize('legacy', [True, False])
def test_classical_v5(legacy):
    receipt, subject = fixture(5, legacy=legacy)
    assert verify_receipt(receipt, Event.load(subject))['schema_version'] == 5


@pytest.fixture
def native(monkeypatch):
    path = os.getenv('OPENETR_TEST_LIBOQS_PATH')
    if not path:
        pytest.skip('Set OPENETR_TEST_LIBOQS_PATH for native witness tests')
    monkeypatch.setenv('OPENETR_LIBOQS_PATH', path)
    return PQBackend(path), PQBackend(path, algorithm='SLH-DSA-SHA2-128s')


@pytest.mark.parametrize('legacy', [True, False])
def test_cross_profiles(native, legacy):
    ml, slh = native
    for author, signer in [(None, ml), (ml, slh), (slh, None), (slh, ml)]:
        receipt, subject = fixture(4 if signer else 5, author, signer, legacy=legacy)
        assert verify_receipt(receipt, Event.load(subject))['event_id'] == subject['id']
        receipt['sig'] = '0' * len(receipt['sig'])
        with pytest.raises(ValueError):
            verify_receipt(receipt, Event.load(subject))


def test_slh_discovery(native, monkeypatch):
    _, slh = native
    receipt, subject = fixture(4, None, slh)
    assert len(receipt['pubkey']) == 66 and receipt['pubkey'].startswith('00')

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def query(self, filters):
            return [] if filters['kinds'] == [0] else [Event.load(subject)]

        async def query_unverified(self, filters, *, limit):
            assert filters['#e'] == [subject['id']]
            return [dict(receipt, sig='00' * 7856), receipt]

    monkeypatch.setattr(openetr, 'RelayClient', Client)
    def lookup():
        history = asyncio.run(openetr.query_openetr_history(DIGEST, ['wss://one.example']))
        return history['candidate_graphs'][0]
    graph = lookup()
    witness, = graph['witnesses']
    assert witness['event'] == receipt and witness['signer_npub'] is None
    env = Environment(loader=FileSystemLoader('app/templates'), autoescape=True)
    html = env.get_template('_openetr_witnesses.html').render(graph=graph, _=str)
    assert 'slh-dsa-sha2-128s' in html and receipt['pubkey'] in html
    monkeypatch.delenv('OPENETR_LIBOQS_PATH')
    graph = lookup()
    assert not graph['witnesses'] and graph['witness_warnings']
