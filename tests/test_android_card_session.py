import asyncio
from contextlib import aclosing
from test_wallets import setup, login, form


def test_native_return_requires_original_session(tmp_path):
    async def run():
        client, sessions, _, _ = setup(tmp_path)
        path = '/account/send/card-session'
        async with aclosing(client):
            assert (await client.post(path, data=form())).status_code == 401
            await login(client, sessions)
            assert (await client.post(path, data={'csrf': 'stale'})).status_code == 403
            assert (await client.post(path, data=form(), headers={'origin': 'https://other.example'})).status_code == 403
            response = await client.post(path, data=form())
            assert response.status_code == 204
            assert response.content == b''
    asyncio.run(run())


def test_pilot_origin_and_signing_key_are_explicit(monkeypatch):
    import httpx
    from app.main import create_app
    from app.config import AuthSettings

    async def run():
        home = 'https://oakgate.safebox.dev'
        fingerprint = ':'.join(['AB'] * 32)
        for origin, key in [(home, ''), (home, 'bad'), ('https://other.example', fingerprint),
                            (home, fingerprint)]:
            monkeypatch.setenv('OAKGATE_ANDROID_PILOT_SHA256', key)
            app = create_app(settings=AuthSettings(origin))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=origin) as client:
                response = await client.get('/.well-known/assetlinks.json')
                if origin != home or key != fingerprint:
                    assert response.status_code == 404
                else:
                    assert response.status_code == 200
                    assert response.json() == [{
                        'relation': ['delegate_permission/common.use_as_origin'],
                        'target': {'namespace': 'android_app',
                                   'package_name': 'dev.safebox.oakgate.pilot.live',
                                   'sha256_cert_fingerprints': [fingerprint]},
                    }]
    asyncio.run(run())
