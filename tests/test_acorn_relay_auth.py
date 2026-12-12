"""Compatibility gate for the optional authenticated Acorn dependency.

Run against the candidate Acorn/Stroma checkout before updating deployment pins.
Older installed Acorn releases skip this gate explicitly.
"""
import asyncio
import json

import pytest

pytest.importorskip('acorn.relay_access', reason='Candidate authenticated Acorn required')

from stroma import Keys, PublishResult, RelayAuthorizationError, RelayClient
from app.wallets import AcornBackend


def test_oakgate_adapter_uses_per_wallet_auth_without_handling_keys(monkeypatch):
    async def run():
        relay = 'wss://private.example/'
        monkeypatch.setenv('ACORN_RELAY_AUTH_RELAYS', relay)
        backend = AcornBackend()
        materials = [{'nsec': Keys().private_key_bech32(), 'relay': relay} for _ in range(2)]
        stored = {}
        denied = False

        async def publish(client, event):
            assert client.url == relay and client.require_auth
            assert await client.signer.get_public_key() == event.pub_key
            stored[event.id] = event
            return [PublishResult(relay, event.id, True)]

        async def query(client, filters):
            assert client.url == relay and client.require_auth
            author = await client.signer.get_public_key()
            if denied:
                raise RelayAuthorizationError('restricted: test denial')
            rows = {}
            for f in filters:
                assert f['authors'] == [author]
                for event in stored.values():
                    if (event.pub_key == author and event.kind in f.get('kinds', [event.kind])
                            and event.id in f.get('ids', [event.id])):
                        rows[event.id] = event
            return list(rows.values())

        # The adapter delegates through real Acorn/Stroma. Only the network
        # boundary is replaced; the local relay suite tests AUTH wire behavior.
        async def publish_one(client, event):
            return (await publish(client, event))[0]
        monkeypatch.setattr(RelayClient, 'publish', publish_one)
        monkeypatch.setattr(RelayClient, 'query', query)
        for index, material in enumerate(materials):
            wallet = backend.wallet(material)
            await wallet.set_wallet_info('health/test', json.dumps({
                'tag':['health/test'], 'type':'generic', 'payload':f'owner {index}',
            }), verify=True)
        lists = await asyncio.gather(*(backend.records(m) for m in materials))
        assert all(len(rows) == 1 for rows in lists)
        assert lists[0][0]['ref'] != lists[1][0]['ref']
        for index, material in enumerate(materials):
            detail = await backend.record_detail(material, lists[index][0]['ref'])
            assert f'owner {index}' in detail['contents']
        denied = True
        with pytest.raises(RelayAuthorizationError):
            await backend.records(materials[0])
    asyncio.run(run())
