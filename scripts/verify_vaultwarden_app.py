"""Run recovered Vaultwarden and a synthetic client in a loopback-only network."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid
from recovery_safety import require_private_restore

ROOT = Path(__file__).resolve().parents[1]
CLIENT_IMAGE = 'homelab-recovery-client:v1'


def run(command, **kwargs):
    return subprocess.run(command, check=True, timeout=180, capture_output=True, **kwargs)


CLIENT_STAGES = {'dependencies', 'isolation', 'initialization', 'alive', 'ui',
                 'account_keys', 'register_token', 'register',
                 'login', 'profile', 'create', 'read', 'decrypt', 'sync'}


def diagnostic_record(stderr):
    """Accept only the small client diagnostic protocol; discard arbitrary output."""
    if not isinstance(stderr, bytes) or len(stderr) > 1024:
        return 'diagnostic unavailable'
    try:
        value = json.loads(stderr)
    except (ValueError, UnicodeError):
        return 'diagnostic unavailable'
    if (not isinstance(value, dict) or set(value) - {'stage', 'kind', 'http_status'}
            or not isinstance(value.get('stage'), str) or value['stage'] not in CLIENT_STAGES
            or value.get('kind') not in ('import', 'http', 'network', 'assertion', 'unexpected')):
        return 'diagnostic unavailable'
    message = 'stage=' + value['stage'] + ' kind=' + value['kind']
    if value['kind'] == 'http':
        code = value.get('http_status')
        if type(code) is not int or not 100 <= code <= 599:
            return 'diagnostic unavailable'
        message += ' http_status=' + str(code)
    elif 'http_status' in value:
        return 'diagnostic unavailable'
    return message


CLIENT_PASS = 'PASS: isolated recovered Vaultwarden UI, disposable-account login and encrypted item write/read/sync.'
PREFLIGHT_PASS = 'PASS: isolated recovery client dependencies and loopback network verified.'


def client_failure_diagnostic(stderr):
    # Warnings may precede the record. Inspect only bounded lines, emit only the
    # allowlisted record, and discard everything else, including raw tracebacks.
    if isinstance(stderr, bytes):
        for line in reversed(stderr[-4096:].splitlines()):
            value = diagnostic_record(line)
            if value != 'diagnostic unavailable':
                return value
    return 'diagnostic unavailable'


def run_client(network, preflight=False):
    command = ['docker', 'run', '--rm', '-i', '--pull', 'never', '--network', network,
               '--label', 'com.centurylinklabs.watchtower.enable=false',
               '--memory', '256m', '--cpus', '1', '--env', 'HOMELAB_RECOVERY_TEST=1',
               '--entrypoint', 'python3', CLIENT_IMAGE, '-B', '-']
    if preflight:
        command.append('--preflight')
    try:
        client = run(command, input=(ROOT / 'scripts/vaultwarden_recovery_client.py').read_bytes())
    except subprocess.CalledProcessError as error:
        started = (isinstance(error.stdout, bytes) and
                   b'RECOVERY_CLIENT_STARTED' in error.stdout[-4096:].splitlines())
        print('FAIL: isolated Vaultwarden client/container command exit_code=' + str(error.returncode)
              + ' client_started=' + ('yes' if started else 'no') + ' '
              + client_failure_diagnostic(error.stderr), flush=True)
        raise
    except subprocess.TimeoutExpired:
        print('FAIL: isolated Vaultwarden client/container command timed out.', flush=True)
        raise
    expected = PREFLIGHT_PASS if preflight else CLIENT_PASS
    if expected.encode() not in client.stdout.splitlines():
        print('FAIL: isolated Vaultwarden client success marker missing.', flush=True)
        raise RuntimeError('Client did not confirm completion')
    print(expected, flush=True)


def preflight_client():
    # No server, restored data, bind mounts, external network or HTTP requests.
    run_client('none', preflight=True)


def verify(restored):
    restored = require_private_restore(restored)
    data = restored / 'data/vaultwarden/data'
    key = data / 'rsa_key.pem'
    if key.is_symlink() or not key.is_file():
        raise RuntimeError('Missing restored Vaultwarden signing key')
    before = hashlib.sha256(key.read_bytes()).digest()
    with sqlite3.connect(data / 'db.sqlite3') as db:
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        counts = {table: db.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in ('users', 'ciphers')}
    settings = data / 'config.json'
    if settings.is_symlink():
        raise RuntimeError('Refuse symlinked restored Vaultwarden configuration')
    if settings.exists():
        config = json.loads(settings.read_text())
        config.update(signups_allowed=True, signups_verify=False, domain='http://localhost',
                      sso_enabled=False, sso_only=False, use_sendmail=False)
        settings.write_text(json.dumps(config))
        settings.chmod(0o600)
    image = run(['docker', 'inspect', 'vaultwarden', '--format', '{{.Image}}'], text=True).stdout.strip()
    # Provision this independent Python/cryptography client image before enabling recovery.
    run(['docker', 'image', 'inspect', CLIENT_IMAGE])
    name = 'vaultwarden-restore-test-' + uuid.uuid4().hex[:12]
    try:
        run(['docker', 'run', '--detach', '--name', name, '--network', 'none',
             '--label', 'com.centurylinklabs.watchtower.enable=false', '--memory', '512m', '--cpus', '1',
             '--mount', f'type=bind,src={data},dst=/data', '--env', 'DOMAIN=http://localhost',
             '--env', 'SIGNUPS_ALLOWED=true', '--env', 'SIGNUPS_VERIFY=false',
             '--env', 'ROCKET_ADDRESS=127.0.0.1', image])
        info = json.loads(run(['docker', 'inspect', name], text=True).stdout)[0]
        assert info['HostConfig']['NetworkMode'] == 'none' and not info['HostConfig']['PortBindings']
        for attempt in range(60):
            health = subprocess.run(['docker', 'exec', name, '/healthcheck.sh'],capture_output=True, timeout=10)
            if health.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Recovered Vaultwarden did not become healthy')
        run_client('container:' + name)
        assert hashlib.sha256(key.read_bytes()).digest() == before
        with sqlite3.connect(data / 'db.sqlite3') as db:
            assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            assert db.execute('SELECT count(*) FROM users').fetchone()[0] == counts['users'] + 1
            assert db.execute('SELECT count(*) FROM ciphers').fetchone()[0] == counts['ciphers'] + 1
        print('PASS: restored Vaultwarden schema, original row counts and signing key retained; synthetic data confined to the disposable copy.', flush=True)
    finally:
        run(['docker', 'rm', '--force', '--volumes', name])
        print('Temporary Vaultwarden container removed.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client-preflight', action='store_true', required=True,
                        help='Check the client image without restoring or mounting data')
    parser.parse_args()
    try:
        preflight_client()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, RuntimeError):
        raise SystemExit(1)
