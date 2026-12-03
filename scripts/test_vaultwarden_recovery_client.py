"""Safe application-test diagnostics; no Docker, real accounts or network."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import urllib.error
from unittest.mock import patch

import vaultwarden_recovery_client as client
import verify_vaultwarden_app as verifier
from verify_vaultwarden_app import client_failure_diagnostic


class ClientDiagnostics(unittest.TestCase):
    def run_client(self, interfaces, responses=()):
        output = io.StringIO()
        with patch.dict(os.environ, {'HOMELAB_RECOVERY_TEST': '1'}), \
                patch.object(client.socket, 'if_nameindex', return_value=interfaces), \
                patch.object(client.urllib.request, 'urlopen', side_effect=responses) as request, \
                contextlib.redirect_stderr(output), contextlib.redirect_stdout(io.StringIO()):
            result = client.main()
        return result, output.getvalue(), request

    def test_isolation_failure_does_not_make_requests(self):
        result, output, request = self.run_client([(1, 'lo'), (2, 'eth0')])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(output), {'stage': 'isolation', 'kind': 'unexpected'})
        request.assert_not_called()

    def test_registration_http_error_reports_only_stage_and_status(self):
        def response(body, content_type):
            from unittest.mock import MagicMock
            value = MagicMock()
            value.__enter__.return_value = value
            value.read.return_value = body
            value.headers = {'Content-Type': content_type}
            return value

        error = urllib.error.HTTPError('http://fixture/sensitive-token', 400,
                                       'sensitive reason', {}, io.BytesIO(b'sensitive body'))
        result, output, request = self.run_client([(1, 'lo')], [
            response(b'"alive"', 'application/json'),
            response(b'<html>fixture</html>', 'text/html'),
            response(b'"fixture-token"', 'application/json'), error])
        self.assertEqual(result, 1)
        self.assertEqual(request.call_count, 4)
        self.assertEqual(json.loads(output), {'stage': 'register', 'kind': 'http', 'http_status': 400})
        self.assertNotIn('sensitive', output)
        self.assertEqual(client_failure_diagnostic(output.encode()),
                         'stage=register kind=http http_status=400')

    def test_unknown_exception_text_is_not_emitted(self):
        result, output, _ = self.run_client([(1, 'lo')], [ValueError('sensitive fixture')])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(output), {'stage': 'alive', 'kind': 'unexpected'})
        self.assertNotIn('sensitive', output)

    def test_parent_rejects_untrusted_diagnostics(self):
        cases = [b'sensitive raw traceback', b'\xff', b'x' * 1025, b'[]', b'null',
                 b'{"stage":"sensitive", "kind":"http", "http_status":400}',
                 b'{"stage":"login", "kind":"sensitive"}',
                 b'{"stage":"login", "kind":"http", "http_status":"sensitive"}',
                 b'{"stage":"login", "kind":"http", "http_status":true}',
                 b'{"stage":"login", "kind":"http", "http_status":999}',
                 b'{"stage":"login", "kind":"http"}',
                 b'{"stage":"login", "kind":"network", "http_status":400}',
                 b'{"stage":[], "kind":"http", "http_status":400}',
                 b'{"stage":"login", "kind":"http", "http_status":400, "body":"sensitive"}']
        for value in cases:
            with self.subTest(value=value):
                self.assertEqual(client_failure_diagnostic(value), 'diagnostic unavailable')


    def test_warning_noise_is_discarded_but_valid_record_is_retained(self):
        output = (b'sensitive warning and path\n' + b'x' * 5000 + b'\n'
                  b'{"stage":"dependencies","kind":"import"}\n')
        self.assertEqual(client_failure_diagnostic(output), 'stage=dependencies kind=import')

    def test_preflight_has_no_http_or_synthetic_account_work(self):
        stdout = io.StringIO()
        with patch.dict(os.environ, {'HOMELAB_RECOVERY_TEST': '1'}), \
                patch.object(client.socket, 'if_nameindex', return_value=[(1, 'lo')]), \
                patch.object(client.urllib.request, 'urlopen') as request, \
                patch.object(client.secrets, 'token_bytes') as entropy, \
                contextlib.redirect_stdout(stdout):
            self.assertEqual(client.main(preflight=True), 0)
        request.assert_not_called()
        entropy.assert_not_called()
        self.assertIn(verifier.PREFLIGHT_PASS, stdout.getvalue())

    def test_import_failure_in_piped_script_has_safe_protocol(self):
        # Execute the actual stdin entrypoint, including imports before main().
        prefix = """import builtins
original_import = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name.startswith('cryptography'):
        raise ModuleNotFoundError('sensitive import detail')
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded_import
"""
        source = prefix + Path(client.__file__).read_text()
        result = subprocess.run([sys.executable, '-B', '-', '--preflight'], input=source,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stderr), {'stage': 'dependencies', 'kind': 'import'})
        self.assertNotIn('sensitive', result.stderr)
        self.assertIn('RECOVERY_CLIENT_STARTED', result.stdout)

    def test_container_launch_failure_reports_code_without_raw_output(self):
        error = subprocess.CalledProcessError(125, ['docker'], output=b'sensitive output',
                                              stderr=b'sensitive Docker failure')
        output = io.StringIO()
        with patch.object(verifier, 'run', side_effect=error), contextlib.redirect_stdout(output):
            with self.assertRaises(subprocess.CalledProcessError):
                verifier.preflight_client()
        self.assertIn('exit_code=125 client_started=no diagnostic unavailable', output.getvalue())
        self.assertNotIn('sensitive', output.getvalue())

    def test_preflight_container_is_bounded_and_has_no_mounts(self):
        result = subprocess.CompletedProcess([], 0, stdout=(verifier.PREFLIGHT_PASS + '\n').encode())
        with patch.object(verifier, 'run', return_value=result) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            verifier.preflight_client()
        command = run.call_args.args[0]
        self.assertEqual(command[command.index('--network') + 1], 'none')
        self.assertEqual(command[command.index('--pull') + 1], 'never')
        self.assertEqual(command[command.index('--memory') + 1], '256m')
        self.assertIn('--preflight', command)
        self.assertNotIn('--mount', command)
        self.assertNotIn('--publish', command)
        self.assertIn(b'def main(preflight=False)', run.call_args.kwargs['input'])

    def test_zero_exit_without_completion_marker_is_not_success(self):
        result = subprocess.CompletedProcess([], 0, stdout=b'RECOVERY_CLIENT_STARTED\n')
        with patch.object(verifier, 'run', return_value=result), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                verifier.preflight_client()


    def registration_flow(self, token_body=b'"fixture-verification-token"', token_type='application/json',
                          finish_status=None, cipher_status=None,
                          profile_id='11111111-2222-4333-8444-555555555555'):
        """Model the documented token/finish API; exercise real client encryption."""
        paths, state = [], {}

        def response(body, content_type='application/json'):
            value = io.BytesIO(body)
            value.headers = {'Content-Type': content_type}
            return value

        def serve(request, timeout):
            self.assertEqual(request.host, '127.0.0.1:80')
            path = client.urllib.parse.urlparse(request.full_url).path
            paths.append(path)
            self.assertEqual(request.get_header('Accept'), 'application/json')
            if path == '/alive':
                return response(b'"alive"')
            if path == '/':
                return response(b'<html>fixture</html>', 'text/html')
            if path == '/identity/accounts/register/send-verification-email':
                state['email'] = json.loads(request.data)['email']
                return response(token_body, token_type)
            if path == '/identity/accounts/register/finish':
                payload = json.loads(request.data)
                self.assertEqual(payload['email'], state['email'])
                self.assertEqual(payload['emailVerificationToken'], 'fixture-verification-token')
                self.assertEqual(payload['kdfIterations'], 600000)
                self.assertTrue(payload['keys']['encryptedPrivateKey'].startswith('2.'))
                from cryptography.hazmat.primitives.serialization import load_der_public_key
                key = load_der_public_key(base64.b64decode(payload['keys']['publicKey']))
                self.assertEqual(key.key_size, 2048)
                state['hash'] = payload['masterPasswordHash']
                if finish_status:
                    raise urllib.error.HTTPError(request.full_url, finish_status,
                                                 'sensitive reason', {}, None)
                return response(b'{"object":"registerFinish"}')
            if path == '/identity/connect/token':
                form = client.urllib.parse.parse_qs(request.data.decode())
                self.assertEqual(form['password'], [state['hash']])
                self.assertEqual(form['username'], [state['email']])
                return response(b'{"access_token":"fixture-access-token"}')
            self.assertEqual(request.get_header('Authorization'), 'Bearer fixture-access-token')
            if path == '/api/accounts/profile':
                return response(json.dumps({'email': state['email'], 'id': profile_id}).encode())
            if path == '/api/ciphers':
                # Vaultwarden 1.37.5 CipherData requires encryptedFor and the
                # POST handler checks it equals the authenticated user's UUID.
                payload = json.loads(request.data)
                self.assertEqual(payload['encryptedFor'], profile_id)
                if cipher_status:
                    raise urllib.error.HTTPError(request.full_url, cipher_status,
                                                 'sensitive reason', {}, None)
                state['cipher'] = dict(payload, id='fixture-cipher')
                return response(json.dumps(state['cipher']).encode())
            if path == '/api/ciphers/fixture-cipher':
                return response(json.dumps(state['cipher']).encode())
            if path == '/api/sync':
                return response(json.dumps({'ciphers': [state['cipher']]}).encode())
            self.fail('Unexpected endpoint: ' + path)

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {'HOMELAB_RECOVERY_TEST': '1'}), \
                patch.object(client.socket, 'if_nameindex', return_value=[(1, 'lo')]), \
                patch.object(client.urllib.request, 'urlopen', side_effect=serve), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = client.main()
        return result, paths, stdout.getvalue(), stderr.getvalue()

    def test_modern_registration_login_and_encrypted_item_round_trip(self):
        for body, content_type in [(b'"fixture-verification-token"', 'application/json'),
                                   (b'fixture-verification-token', 'text/plain')]:
            with self.subTest(content_type=content_type):
                result, paths, stdout, stderr = self.registration_flow(body, content_type)
                self.assertEqual(result, 0)
                self.assertEqual(stderr, '')
                self.assertIn(verifier.CLIENT_PASS, stdout)
                self.assertEqual(paths.count('/identity/accounts/register/finish'), 1)
                self.assertNotIn('/identity/accounts/register', paths)
                self.assertEqual(paths[-1], '/api/sync')
                self.assertNotIn('fixture-verification-token', stdout)
                self.assertNotIn('fixture-access-token', stdout)

    def test_invalid_registration_token_stops_before_account_creation(self):
        for body, content_type in [(b'', 'text/plain'), (b'null', 'application/json'),
                                   (b'{}', 'application/json'), (b'"two words"', 'application/json'),
                                   (b'x' * 16385, 'text/plain')]:
            with self.subTest(body=body[:20]):
                result, paths, stdout, stderr = self.registration_flow(body, content_type)
                self.assertEqual(result, 1)
                self.assertEqual(paths[-1], '/identity/accounts/register/send-verification-email')
                self.assertEqual(json.loads(stderr), {'stage': 'register_token', 'kind': 'unexpected'})
                self.assertNotIn('PASS:', stdout)

    def test_failed_registration_is_never_replayed_or_followed_by_login(self):
        result, paths, stdout, stderr = self.registration_flow(finish_status=500)
        self.assertEqual(result, 1)
        self.assertEqual(paths[-1], '/identity/accounts/register/finish')
        self.assertEqual(paths.count('/identity/accounts/register/finish'), 1)
        self.assertEqual(json.loads(stderr), {'stage': 'register', 'kind': 'http', 'http_status': 500})
        self.assertNotIn('sensitive', stderr)
        self.assertNotIn('PASS:', stdout)


    def test_cipher_validation_failure_is_not_replayed_or_reported_as_success(self):
        result, paths, stdout, stderr = self.registration_flow(cipher_status=422)
        self.assertEqual(result, 1)
        self.assertEqual(paths[-1], '/api/ciphers')
        self.assertEqual(paths.count('/api/ciphers'), 1)
        self.assertEqual(json.loads(stderr), {'stage': 'create', 'kind': 'http', 'http_status': 422})
        self.assertNotIn('PASS:', stdout)
        self.assertNotIn('sensitive', stderr)

    def test_invalid_profile_uuid_stops_before_cipher_write(self):
        for value in (None, '', 'not-a-uuid'):
            with self.subTest(value=value):
                result, paths, stdout, stderr = self.registration_flow(profile_id=value)
                self.assertEqual(result, 1)
                self.assertEqual(paths[-1], '/api/accounts/profile')
                self.assertEqual(json.loads(stderr), {'stage': 'profile', 'kind': 'unexpected'})
                self.assertNotIn('PASS:', stdout)


if __name__ == '__main__':
    unittest.main()
