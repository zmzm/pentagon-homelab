"""Cloudflared recovery prerequisites, without real credentials or restores."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

import yaml

spec = importlib.util.spec_from_file_location('verify_backup', Path(__file__).with_name('verify-backup.py'))
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class CloudflaredRecovery(unittest.TestCase):
    def write(self, root, name, content):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def compose(self, root, environment=None):
        service = {'command': 'tunnel run'}
        if environment is not None:
            service['environment'] = environment
        self.write(root, 'apps/cloudflared/docker-compose.yml',
                   yaml.safe_dump({'services': {'cloudflared': service}}))

    def test_token_snapshot_needs_no_legacy_files(self):
        for value in ('fixture-token', '"fixture-token" # fixture comment', "'fixture-token'"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.compose(root, {'TUNNEL_TOKEN': '${TUNNEL_TOKEN:?TUNNEL_TOKEN is required}'})
                self.write(root, 'apps/cloudflared/.env', 'OTHER=fixture\nTUNNEL_TOKEN=' + value + '\n')
                self.assertEqual(backup.verify_cloudflared_recovery(root), 'token')

    def test_missing_empty_interpolated_duplicate_or_malformed_token_fails(self):
        cases = (None, '', 'TUNNEL_TOKEN=\n', 'TUNNEL_TOKEN=""\n',
                 'TUNNEL_TOKEN=${EXTERNAL_SECRET}\n',
                 'TUNNEL_TOKEN=fixture-token\nTUNNEL_TOKEN=second\n',
                 'TUNNEL_TOKEN="fixture-secret\n', 'TUNNEL_TOKEN="two words"\n')
        for content in cases:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.compose(root, {'TUNNEL_TOKEN': '${TUNNEL_TOKEN}'})
                if content is not None:
                    self.write(root, 'apps/cloudflared/.env', content)
                with self.assertRaises(RuntimeError) as raised:
                    backup.verify_cloudflared_recovery(root)
                self.assertNotIn('fixture-secret', str(raised.exception))

    def test_list_environment_and_export_assignment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.compose(root, ['TUNNEL_TOKEN=${TUNNEL_TOKEN}'])
            self.write(root, 'apps/cloudflared/.env', 'export TUNNEL_TOKEN=fixture-token\n')
            self.assertEqual(backup.verify_cloudflared_recovery(root), 'token')

    def test_different_token_source_is_not_satisfied_by_unrelated_env(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.compose(root, {'TUNNEL_TOKEN': '${OTHER_TOKEN}'})
            self.write(root, 'apps/cloudflared/.env', 'TUNNEL_TOKEN=fixture-token\n')
            with self.assertRaises(RuntimeError):
                backup.verify_cloudflared_recovery(root)

    def test_symlinked_token_or_parent_is_rejected(self):
        for parent_link in (False, True):
            with self.subTest(parent_link=parent_link), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / 'restored'
                self.compose(root, {'TUNNEL_TOKEN': '${TUNNEL_TOKEN}'})
                outside = self.write(Path(directory), 'outside/token.env', 'TUNNEL_TOKEN=fixture-token\n')
                path = root / 'apps/cloudflared/.env'
                if parent_link:
                    compose = (path.parent / 'docker-compose.yml').read_text()
                    (path.parent / 'docker-compose.yml').unlink()
                    path.parent.rmdir()
                    self.write(outside.parent, 'docker-compose.yml', compose)
                    path.parent.symlink_to(outside.parent, target_is_directory=True)
                else:
                    path.symlink_to(outside)
                with self.assertRaises(RuntimeError):
                    backup.verify_cloudflared_recovery(root)

    def test_legacy_snapshot_still_requires_config_and_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.compose(root)
            with self.assertRaises(RuntimeError):
                backup.verify_cloudflared_recovery(root)
            self.write(root, 'data/cloudflared/config.yml', 'tunnel: fixture\n')
            with self.assertRaises(RuntimeError):
                backup.verify_cloudflared_recovery(root)
            self.write(root, 'data/cloudflared/fixture.json', '{}')
            self.assertEqual(backup.verify_cloudflared_recovery(root), 'local')


if __name__ == '__main__':
    unittest.main()
