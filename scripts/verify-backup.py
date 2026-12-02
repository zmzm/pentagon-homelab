#!/usr/bin/env python3
"""Restore the newest Backrest snapshot into private temporary storage and verify it.

Run from any directory with sudo. Credentials stay in the child process environment.
Optional Vaultwarden checks exercise an isolated restored application.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import yaml

ROOT = Path(__file__).resolve().parents[1]


def require_recovery_file(restored, name):
    path = restored / name
    # Never follow a restored link into production or another restored location.
    for parent in path.parents:
        if parent == restored:
            break
        if parent.is_symlink():
            raise RuntimeError('Invalid recovery file.')
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError('Missing, empty, or symlinked recovery file: ' + name)
    return path


def verify_cloudflared_recovery(restored):
    compose = require_recovery_file(restored, 'apps/cloudflared/docker-compose.yml')
    service = yaml.safe_load(compose.read_text())['services']['cloudflared']
    environment = service.get('environment') or {}
    if isinstance(environment, list):
        entries = [item.partition('=') for item in environment
                   if isinstance(item, str) and item.partition('=')[0] == 'TUNNEL_TOKEN']
        if len(entries) > 1:
            raise RuntimeError('Ambiguous restored Cloudflared environment.')
        token_mode = bool(entries)
        token_setting = entries[0][2] if entries and entries[0][1] else None
    elif isinstance(environment, dict):
        token_mode = 'TUNNEL_TOKEN' in environment
        token_setting = environment.get('TUNNEL_TOKEN')
    else:
        raise RuntimeError('Unsupported restored Cloudflared environment.')
    if token_mode:
        if token_setting is not None and (not isinstance(token_setting, str) or
                not re.fullmatch(r'\$\{TUNNEL_TOKEN(?::\?[^}]*)?\}|\$TUNNEL_TOKEN', token_setting)):
            raise RuntimeError('Unsupported restored Cloudflared token source.')
        path = require_recovery_file(restored, 'apps/cloudflared/.env')
        assignments = []
        for line in path.read_text().splitlines():
            match = re.match(r'^\s*(?:export\s+)?TUNNEL_TOKEN\s*=(.*)$', line)
            if match:
                try:
                    assignments.append(shlex.split(match[1], comments=True))
                except ValueError:
                    raise RuntimeError('Invalid restored Cloudflared token assignment.') from None
        if len(assignments) != 1 or len(assignments[0]) != 1:
            raise RuntimeError('Missing or ambiguous restored Cloudflared token assignment.')
        token = assignments[0][0]
        if not token or '$' in token or any(char.isspace() for char in token):
            raise RuntimeError('Restored Cloudflared token must be a nonempty literal.')
        # Presence is an offline recovery prerequisite, not token validity or
        # recovery of remotely managed ingress. Never connect or emit the value.
        return 'token'
    require_recovery_file(restored, 'data/cloudflared/config.yml')
    credentials = list((restored / 'data/cloudflared').glob('*.json'))
    if not credentials:
        raise RuntimeError('Missing restored Cloudflare Tunnel credentials.')
    for path in credentials:
        require_recovery_file(restored, str(path.relative_to(restored)))
    return 'local'


def main(argv=None):
    if os.geteuid() != 0:
        raise SystemExit('Run with sudo to read Backrest credentials and restore ownership.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--usb', action='store_true', help='Test the identified USB repository')
    parser.add_argument('--vaultwarden-app', action='store_true', help='Also start isolated restored Vaultwarden and test a synthetic account and encrypted item')
    args = parser.parse_args(argv)
    config = json.loads((ROOT / 'data/backrest/config/config.json').read_text())
    repo = next(r for r in config['repos'] if r['id'] == 'home-lab')
    if repo['uri'] != '/repos/restic' or repo.get('commandPrefix'):
        raise SystemExit('Repository settings changed; review this script before running.')
    env = {k: v for k, v in os.environ.items() if not k.startswith('RESTIC_')}
    env['RESTIC_PASSWORD'] = repo['password']
    repository = ROOT / 'backups/restic'
    if args.usb:
        from backup_usb import usb_repository
        repository = usb_repository()
    print('Testing repository:', repository, flush=True)
    command = ['restic', '--no-cache', '--repo', str(repository)]

    def restic(*args, capture=False):
        return subprocess.run(command + list(args), env=env, check=True,
                              text=True, capture_output=capture)

    snapshots = json.loads(restic('snapshots', '--json', '--tag', 'plan:pentagon-backup',
                                 capture=True).stdout)
    snapshot = max(snapshots, key=lambda s: s['time'])
    size = snapshot.get('summary', {}).get('total_bytes_processed')
    if not size or shutil.disk_usage('/tmp').free < size + 512 * 1024 * 1024:
        raise SystemExit('Insufficient temporary space or snapshot size unavailable.')
    print('Snapshot:', snapshot['short_id'], snapshot['time'], flush=True)
    # TemporaryDirectory is mode 0700. Restored secrets remain private and are deleted
    # on success or failure; the production data directory is never a restore target.
    with tempfile.TemporaryDirectory(prefix='homelab-restore-', dir='/tmp') as target:
        restic('restore', snapshot['id'], '--target', target, '--verify')
        restored = Path(target) / 'userdata/homelab'
        required = [
            'data/vaultwarden/data/db.sqlite3',
            'data/backrest/config/config.json',
        ]
        for name in required:
            require_recovery_file(restored, name)
        backup_config = json.loads((restored / 'data/backrest/config/config.json').read_text())
        if not any(r.get('password') for r in backup_config.get('repos', [])):
            raise RuntimeError('Restored Backrest config has no repository password.')
        verify_cloudflared_recovery(restored)
        db = restored / 'data/vaultwarden/data/db.sqlite3'
        # Writable connection permits recovery from the restored WAL; only temporary
        # restored files can be modified. No production DB is opened.
        with sqlite3.connect(db) as connection:
            result = connection.execute('PRAGMA integrity_check').fetchall()
            if result != [('ok',)]:
                raise RuntimeError('Restored Vaultwarden database failed integrity check.')
        print('PASS: full restore verified; required recovery files present; '
              'Vaultwarden SQLite integrity OK.', flush=True)
        if args.vaultwarden_app:
            from verify_vaultwarden_app import verify
            verify(restored)
        print('LIMIT: replacement-host provisioning and external recovery are not tested.', flush=True)
    print('Temporary restored data removed.', flush=True)


if __name__ == '__main__':
    main()
