"""Read a signed payment-address hint without granting a relay delivery authority."""
import asyncio
import json
import re

import aiohttp
from stroma import Event, RelayClient

from app.identity import PublicResolver
from app.zaps import public_relay


def lookup_url(value):
    """Accept ordinary public DNS names only, with optional WSS scheme and path."""
    value = value.strip()
    if not value.startswith('wss://'):
        value = 'wss://' + value
    if len(value) > 512 or not re.fullmatch(
            r'wss://(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+'
            r'[a-zA-Z]{2,63}(?::443)?(?:/[a-zA-Z0-9._~/-]*)?', value):
        raise ValueError('Invalid lookup relay')
    return public_relay(value)


async def _reject_redirect(*args):
    raise ValueError('Relay redirects are not supported')


def _public_session(**kwargs):
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(_reject_redirect)
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(resolver=PublicResolver()),
                                 trace_configs=[trace], trust_env=False, **kwargs)


async def profile_addresses(relay, pubkey):
    """Only the latest verified kind-0 event can suggest a directory lookup."""
    client = RelayClient(lookup_url(relay), timeout=5, max_msg_size=65536, session_factory=_public_session)
    async with asyncio.timeout(5):
        rows = await client.query_unverified({'authors': [pubkey], 'kinds': [0], 'limit': 1}, limit=4)
    events = []
    for row in rows:
        event = Event.load(row)
        if event.kind == 0 and event.pub_key == pubkey and event.is_valid():
            events.append(event)
    if not events:
        return []
    latest = min(events, key=lambda e: (-int(e.created_at), e.id))
    profile = json.loads(latest.content)
    if not isinstance(profile, dict):
        return []
    hints = []
    for field in ('nip05', 'lud16'):
        value = profile.get(field)
        if isinstance(value, str) and len(value) <= 254 and re.fullmatch(
                r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+', value) and value.lower() not in hints:
            hints.append(value.lower())
    return hints
