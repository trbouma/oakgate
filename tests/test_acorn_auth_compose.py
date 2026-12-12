"""Check optional wallet AUTH wiring without reading .env or starting containers."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

ROOT = Path(__file__).parents[1]


def test_auth_only_passed_to_app_and_examples_default_off():
    services = yaml.safe_load((ROOT / 'compose.yaml').read_text())['services']
    assert services['app']['environment']['ACORN_RELAY_AUTH_RELAYS'] == '${ACORN_RELAY_AUTH_RELAYS:-}'
    for name, service in services.items():
        if name != 'app':
            assert 'ACORN_RELAY_AUTH_RELAYS' not in service.get('environment', {})
    for filename in ('.env.example', '.env.dev.example'):
        assert re.search(r'^ACORN_RELAY_AUTH_RELAYS=$', (ROOT / filename).read_text(), re.M)


@pytest.mark.parametrize('value', [None, 'wss://relay.example.test,wss://second.example.test'])
def test_compose_renders_auth_setting(value):
    if not shutil.which('docker'):
        pytest.skip('Docker Compose CLI unavailable')
    env = {'PATH': os.environ['PATH']}
    text = (ROOT / 'compose.yaml').read_text()
    env.update({key: 'synthetic-test-only' for key in re.findall(r'\$\{([A-Z_]+):\?', text)})
    for key in ('OAKGATE_DATA_DIR', 'KEYCLOAK_DATA_DIR', 'OAKGATE_POSTGRES_DATA_DIR'):
        env[key] = '/tmp/oakgate-compose-test'
    if value is not None:
        env['ACORN_RELAY_AUTH_RELAYS'] = value
    result = subprocess.run(
        ['docker', 'compose', '--env-file', '/dev/null', '-f', 'compose.yaml', 'config', '--format', 'json'],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['services']['app']['environment']['ACORN_RELAY_AUTH_RELAYS'] == (value or '')
