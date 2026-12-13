"""Public observation receipts; no authorization or clock trust decision."""
import hashlib
import json
import os
from functools import lru_cache

from stroma import Event, validate_signed_event
from stroma.event_algorithms import select_algorithm
from stroma.pq import PQBackend

CLASSICAL = 'nostr-schnorr-secp256k1-v1'
MAX_INTEGER = 2**53 - 1


@lru_cache(maxsize=2)
def _backend(path):
    return PQBackend(path)


def _verify(event):
    key = event['pubkey']
    tags = event['tags']
    try:
        algorithm = select_algorithm(key, tags)
        historical = False
    except ValueError:
        historical = True
        algorithm = 'schnorr' if ['alg', 'schnorr'] in tags else None
    backend = None
    if algorithm != 'schnorr':
        path = os.environ.get('OPENETR_LIBOQS_PATH', '').strip()
        if not path:
            raise ValueError('PQ verification unavailable')
        backend = _backend(path)
    return validate_signed_event(event, pq_backend=backend, allow_historical=historical), historical


def _profile(algorithm):
    return CLASSICAL if algorithm == 'schnorr' else f'nostr-{algorithm.lower()}-event-id-v1'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_receipt(receipt, subject):
    """Validate the original signed bytes and Spurline receipt versions 1-5."""
    receipt = receipt.data() if isinstance(receipt, Event) else receipt
    subject = subject.data()
    _require(subject['kind'] in (1415, 1416), 'Unsupported subject kind')
    body = json.loads(receipt['content'])
    _require(isinstance(body, dict), 'Invalid receipt body')
    version = body.get('schema_version')
    _require(type(version) is int and 1 <= version <= 5, 'Unsupported receipt version')
    receipt_algorithm, old_receipt = _verify(receipt)
    subject_algorithm, _ = _verify(subject)
    _require(subject['created_at'] <= MAX_INTEGER, 'Subject time exceeds receipt profile range')
    fields = {'schema', 'schema_version', 'subject_profile', 'event_id',
              'signed_event_digest', 'observed_at_ms', 'issued_at_ms',
              'clock_uncertainty_ms', 'validation', 'observation_mode',
              'witness_policy_digest', 'authorization_event_id'}
    if version in (2, 3):
        fields |= {'clock_accuracy', 'clock_basis'}
    if version in (4, 5):
        fields |= {'receipt_profile', 'witness_service_pubkey', 'clock_mode'}
    _require(set(body) == fields and json.dumps(body, sort_keys=True, separators=(',', ':'),
             ensure_ascii=False) == receipt['content'], 'Noncanonical receipt content or unexpected fields')
    _require(body['schema'] == 'org.spurline.observation-receipt'
             and receipt['kind'] == 1418 and subject['kind'] != 1418,
             'Invalid receipt schema or subject kind')
    _require(body['subject_profile'] == _profile(subject_algorithm)
             and body['validation'] == 'event-id-and-signature'
             and body['observation_mode'] in ('live', 'backfill'), 'Invalid subject profile')
    if version <= 3:
        _require(receipt_algorithm == subject_algorithm == 'schnorr', 'Legacy receipts require classical signatures')
    else:
        _require(body['receipt_profile'] == _profile(receipt_algorithm), 'Receipt signing profile mismatch')
        public = body['witness_service_pubkey']
        _require(isinstance(public, str) and len(public) == 64
                 and all(c in '0123456789abcdef' for c in public), 'Invalid service public key')
        _require((version == 4 and receipt_algorithm != 'schnorr') or
                 (version == 5 and receipt_algorithm == 'schnorr' and public == receipt['pubkey']),
                 'Receipt signer does not match version or service binding')
    for field in ('observed_at_ms', 'issued_at_ms'):
        _require(type(body[field]) is int and 0 <= body[field] <= MAX_INTEGER, 'Invalid receipt time')
    _require(body['observed_at_ms'] <= body['issued_at_ms']
             and receipt['created_at'] == body['issued_at_ms'] // 1000, 'Inconsistent receipt times')
    mode = body.get('clock_mode', {1: 'bounded', 2: 'operational', 3: 'system'}.get(version))
    _require(mode in ('bounded', 'operational', 'system'), 'Invalid clock mode')
    uncertainty = body['clock_uncertainty_ms']
    if mode == 'bounded':
        _require(type(uncertainty) is int and 0 <= uncertainty
                 and body['observed_at_ms'] + uncertainty <= MAX_INTEGER, 'Invalid clock uncertainty')
    else:
        _require(uncertainty is None, 'Clock uncertainty must be unspecified')
    if version in (2, 3):
        _require(body['clock_accuracy'] == 'unspecified' and body['clock_basis'] ==
                 ('system-clock' if version == 3 else 'ntp-synchronized-system-clock'), 'Invalid clock declarations')
    for field in ('witness_policy_digest', 'authorization_event_id'):
        value = body[field]
        _require(isinstance(value, str) and len(value) == 64
                 and all(c in '0123456789abcdef' for c in value), 'Invalid evidence reference')
    digest = hashlib.sha256(b'spurline.observed-signed-event.v1\x00' +
                            bytes.fromhex(subject['id']) + bytes.fromhex(subject['sig'])).hexdigest()
    _require(body['event_id'] == subject['id'] and body['signed_event_digest'] == digest,
             'Receipt does not bind the exact signed subject')
    key = subject['pubkey']
    author = key if subject_algorithm == 'schnorr' else f'{subject_algorithm}~{key}'
    tags = [['e', subject['id']], ['p', author], ['k', str(subject['kind'])],
            ['t', f'spurline-observation-receipt-v{version}']]
    if version == 4 and not (old_receipt and receipt_algorithm == 'ML-DSA-44'):
        tags.append(['alg', receipt_algorithm])
    if version == 5 and old_receipt:
        tags.append(['alg', 'schnorr'])
    bare_tags = [tags[0], ['p', key], *tags[2:]]
    # Older Spurline used bare references before marked keys existed.
    bare_pq = author != key and len(key) != 66 and receipt['tags'] == bare_tags
    _require(receipt['tags'] == tags or bare_pq, 'Receipt tags do not match subject and profile')
    return body


def collect_receipts(results, relays, subjects):
    receipts = {}
    rejected = set()
    for relay, result in zip(relays, results):
        if isinstance(result, BaseException):
            continue
        for candidate in result:
            raw = candidate.data() if isinstance(candidate, Event) else candidate
            if not isinstance(raw, dict) or raw.get('kind') != 1418:
                continue
            try:
                tag = raw['tags'][0]
                if not isinstance(tag, list) or len(tag) != 2 or tag[0] != 'e':
                    raise ValueError('Missing event reference')
                for subject in subjects.get(tag[1], []):
                    try:
                        body = verify_receipt(raw, subject)
                        break
                    except (ValueError, TypeError, KeyError, RuntimeError, OverflowError):
                        continue
                else:
                    raise ValueError('No matching verified subject')
            except (ValueError, TypeError, KeyError, IndexError, OverflowError):
                rejected.add(str(raw.get('id', '')))
                continue
            item = receipts.setdefault(raw['id'], {'id': raw['id'], 'signer': raw['pubkey'],
                'body': body, 'event': raw, 'sources': []})
            if relay not in item['sources']:
                item['sources'].append(relay)
    return list(receipts.values()), len(rejected - receipts.keys())
