"""Safe application-test diagnostics; no Docker, real accounts or network."""
import contextlib
import io
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

import vaultwarden_recovery_client as client
from verify_vaultwarden_app import client_failure_diagnostic


class ClientDiagnostics(unittest.TestCase):
    def run_client(self, interfaces, responses=()):
        output = io.StringIO()
        with patch.dict(os.environ, {'HOMELAB_RECOVERY_TEST': '1'}), \
                patch.object(client.socket, 'if_nameindex', return_value=interfaces), \
                patch.object(client.urllib.request, 'urlopen', side_effect=responses) as request, \
                contextlib.redirect_stderr(output):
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
            response(b'<html>fixture</html>', 'text/html'), error])
        self.assertEqual(result, 1)
        self.assertEqual(request.call_count, 3)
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


if __name__ == '__main__':
    unittest.main()
