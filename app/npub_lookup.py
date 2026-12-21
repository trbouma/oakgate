"""Read signed public metadata without granting the lookup relay delivery authority."""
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


async def _latest_event(relay, pubkey, kind):
    """Bound candidates and verify the signature, author and kind independently of the relay."""
    client = RelayClient(lookup_url(relay), timeout=5, max_msg_size=65536, session_factory=_public_session)
    async with asyncio.timeout(5):
        rows = await client.query_unverified({'authors': [pubkey], 'kinds': [kind], 'limit': 1}, limit=4)
    events = []
    for row in rows:
        try:
            event = Event.load(row)
            if event and event.kind == kind and event.pub_key == pubkey and event.is_valid():
                events.append(event)
        except (ValueError, TypeError, KeyError):
            continue
    return min(events, key=lambda e: (-int(e.created_at), e.id), default=None)


async def signed_inbox(relay, pubkey, allowed_relays):
    # A newer empty list withdraws the previous inbox. Never substitute the
    # search relay, a profile hint or the sender's relay for a missing tag.
    latest = await _latest_event(relay, pubkey, 10050)
    if latest is None:
        return None
    for tag in latest.tags:
        if len(tag) < 2 or tag[0] != 'relay' or not isinstance(tag[1], str):
            continue
        try:
            target = public_relay(tag[1])
        except ValueError:
            continue
        if target in allowed_relays:
            return target, latest.id
    return None


async def profile_addresses(relay, pubkey):
    # Only the latest verified kind-0 event can suggest a directory lookup.
    latest = await _latest_event(relay, pubkey, 0)
    if latest is None:
        return []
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
