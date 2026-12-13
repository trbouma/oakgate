import asyncio
import hashlib
import json

import pytest
from jinja2 import Environment, FileSystemLoader
from app import openetr
from app.openetr_witnesses import verify_receipt, collect_receipts
from test_openetr import signed, DIGEST


def receipt(subject, version=3, **changes):
    body = dict(schema="org.spurline.observation-receipt", schema_version=version,
        subject_profile="nostr-schnorr-secp256k1-v1", event_id=subject.id,
        signed_event_digest=hashlib.sha256(b"spurline.observed-signed-event.v1\x00"
            + bytes.fromhex(subject.id) + bytes.fromhex(subject.sig)).hexdigest(),
        observed_at_ms=200000, issued_at_ms=201000, clock_uncertainty_ms=10 if version == 1 else None,
        validation="event-id-and-signature", observation_mode="live",
        witness_policy_digest="ab" * 32, authorization_event_id="cd" * 32)
    if version in (2, 3):
        body.update(clock_accuracy="unspecified",
                    clock_basis="system-clock" if version == 3 else "ntp-synchronized-system-clock")
    body.update(changes)
    return signed(1418, key="02" * 32, time=201,
        tags=[["e", subject.id], ["p", subject.pub_key], ["k", str(subject.kind)],
              ["t", f"spurline-observation-receipt-v{version}"]],
        content=json.dumps(body, sort_keys=True, separators=(",", ":")))


@pytest.mark.parametrize("version", [1, 2, 3])
def test_supported_profiles(version):
    subject = signed()
    assert verify_receipt(receipt(subject, version), subject)["schema_version"] == version


@pytest.mark.parametrize("changes", [dict(signed_event_digest="00" * 32),
    dict(event_id="00" * 32), dict(observed_at_ms=202000), dict(issued_at_ms=True),
    dict(clock_uncertainty_ms=0), dict(schema_version=4), dict(extra="unrecognized"),
    dict(authorization_event_id="invalid")])
def test_reject_invalid_profile(changes):
    subject = signed()
    with pytest.raises(ValueError):
        verify_receipt(receipt(subject, **changes), subject)


def test_signature_and_deduplication():
    subject = signed()
    event = receipt(subject)
    items, rejected = collect_receipts([[event], [event]], ["one", "two"], {subject.id: [subject]})
    assert rejected == 0 and len(items) == 1
    assert items[0]["sources"] == ["one", "two"]
    event.content = "tampered"
    with pytest.raises(ValueError):
        verify_receipt(event, subject)


def test_query_and_render(monkeypatch):
    subject = signed()
    event = receipt(subject)
    calls = []
    class Client:
        def __init__(self, relay, **kwargs):
            self.relay = relay
        async def query_unverified(self, filters, *, limit):
            assert limit == 100
            return [item.data() for item in await self.query(filters)]
        async def query(self, filters):
            calls.append((self.relay, filters))
            if filters["kinds"] == [1418]:
                assert filters["#e"] == [subject.id]
                if self.relay == "wss://two.example":
                    raise TimeoutError()
                return [event]
            return [] if filters["kinds"] == [0] else [subject]
    monkeypatch.setattr(openetr, "RelayClient", Client)
    monkeypatch.setattr("app.zaps.public_relay", lambda url: url)
    history = asyncio.run(openetr.query_openetr_history(DIGEST, ["wss://one.example", "wss://two.example"]))
    graph = history["candidate_graphs"][0]
    assert len(graph["witnesses"]) == 1
    assert graph["witness_warnings"]
    assert history["verification"]["aggregate_state"] == "anchored"
    assert history["verification"]["evidence"] == [subject.data(), subject.data()]
    env = Environment(loader=FileSystemLoader("app/templates"), autoescape=True)
    graph["witnesses"][0]["sources"] = ["<script>bad</script>"]
    html = env.get_template("_openetr_witnesses.html").render(graph=graph, _=lambda s: s)
    assert "Witness events" in html and event.id in html
    assert "&lt;script&gt;" in html and "<script>bad" not in html
    assert "have not been independently assessed" in html


def test_no_witness_panel_without_receipts():
    env = Environment(loader=FileSystemLoader("app/templates"), autoescape=True)
    assert not env.get_template("_openetr_witnesses.html").render(graph={}, _=lambda s: s).strip()


def test_prominent_findings_are_sibling_disclosures_with_unique_anchor_details():
    from html.parser import HTMLParser
    subject = signed()
    other = signed(time=101)
    history = openetr.build_openetr_history(DIGEST, [subject, other], [])
    event = receipt(subject)
    items, _ = collect_receipts([[event]], ['wss://relay.example'], {subject.id: [subject]})
    items[0].update(signer_npub='npub-example', observed_at_ms_display='Observed', issued_at_ms_display='Issued')
    history['candidate_graphs'][0]['witnesses'] = items
    env = Environment(loader=FileSystemLoader('app/templates'), autoescape=True)
    html = env.get_template('_record_check_findings.html').render(
        history=history, _=lambda s: s, ngettext=lambda one, many, count: one if count == 1 else many)
    class Disclosures(HTMLParser):
        def __init__(self):
            super().__init__()
            self.depth = 0
            self.panes = []
        def handle_starttag(self, tag, attrs):
            if tag == 'details':
                if dict(attrs).get('class') == 'record-finding-pane':
                    self.panes.append(self.depth)
                assert 'open' not in dict(attrs)
                self.depth += 1
        def handle_endtag(self, tag):
            if tag == 'details':
                self.depth -= 1
                assert self.depth >= 0
    parsed = Disclosures()
    parsed.feed(html)
    assert parsed.panes == [0, 0, 0] and parsed.depth == 0
    assert html.count('Anchor record found') == 2
    assert html.count('Witness record found') == 1
    assert html.count('id="openetr-anchor-signer-heading-1"') == 1
    assert html.count('id="openetr-anchor-signer-heading-2"') == 1
    assert 'have not been independently assessed' in html


def test_failed_witness_lookup_does_not_claim_found():
    env = Environment(loader=FileSystemLoader('app/templates'), autoescape=True)
    html = env.get_template('_openetr_witnesses.html').render(
        graph={'witnesses': [], 'witness_warnings': ['Source unavailable']},
        prominent_witnesses=True, _=lambda s: s)
    assert 'Witness lookup incomplete' in html
    assert 'Witness record found' not in html
