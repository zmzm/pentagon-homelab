"""Regression checks for alert decisions; does not stop production services."""
import collections
import unittest
from unittest.mock import patch
import json
from pathlib import Path
import tempfile
import urllib.error
import io
import os
import subprocess
from types import SimpleNamespace

import monitor


class BackupAlerts(unittest.TestCase):
    def operation(self, status, start, end=None, **extra):
        return {'operationBackup': {}, 'status': status,
                'unixTimeStartMs': str(start * 1000),
                'unixTimeEndMs': str((end or start) * 1000), **extra}

    def test_future_scheduled_run_does_not_hide_actual_failure(self):
        operations = [self.operation('STATUS_SUCCESS', 100),
                      self.operation('STATUS_ERROR', 200),
                      self.operation('STATUS_PENDING', 10000)]
        result = monitor.backup_status(operations, {'maximum_age_hours': 36}, 300)
        self.assertEqual(result['level'], 'critical')
        self.assertIn('STATUS_ERROR', result['message'])

    def test_new_success_recovers_from_previous_failure(self):
        operations = [self.operation('STATUS_ERROR', 100),
                      self.operation('STATUS_SUCCESS', 200)]
        self.assertEqual(monitor.backup_status(operations, {'maximum_age_hours': 36}, 300)['level'], 'ok')

    def test_dry_run_does_not_count_as_a_recoverable_backup(self):
        operation = self.operation('STATUS_SUCCESS', 200, operationBackup={'dryRun': True})
        self.assertEqual(monitor.backup_status([operation], {'maximum_age_hours': 36}, 300)['level'], 'critical')

    def test_stale_backup_alerts_even_if_latest_run_succeeded(self):
        result = monitor.backup_status([self.operation('STATUS_SUCCESS', 100)],
                                       {'maximum_age_hours': 36}, 37 * 3600)
        self.assertEqual(result['level'], 'critical')
        self.assertIn('hours old', result['message'])


class AlertLifecycle(unittest.TestCase):
    def test_no_duplicate_alert_then_reminder_and_recovery(self):
        problem = {'backup': {'level': 'critical', 'message': 'Backup failed'}}
        messages, first = monitor.transitions({}, problem, 1000, 600)
        self.assertEqual(len(messages), 1)
        messages, second = monitor.transitions(first, problem, 1300, 600)
        self.assertEqual(messages, [])
        messages, third = monitor.transitions(second, problem, 1600, 600)
        self.assertEqual(len(messages), 1)
        messages, _ = monitor.transitions(third, {'backup': {'level': 'ok', 'message': 'Backup succeeded'}}, 1700, 600)
        self.assertEqual(len(messages), 1)
        self.assertIn('RECOVERED', messages[0])

    def test_severity_escalation_alerts_before_reminder(self):
        _, first = monitor.transitions({}, {'disk': {'level': 'warning', 'message': '85%'}}, 1000, 600)
        messages, _ = monitor.transitions(first, {'disk': {'level': 'critical', 'message': '95%'}}, 1001, 600)
        self.assertEqual(len(messages), 1)
        self.assertIn('CRITICAL', messages[0])

    def test_healthy_first_run_does_not_send_recovery_alerts(self):
        messages, _ = monitor.transitions({}, {'disk': {'level': 'ok', 'message': 'Healthy'}}, 1000, 600)
        self.assertEqual(messages, [])

    def test_low_free_space_alerts_on_large_disks_below_percent_threshold(self):
        usage = collections.namedtuple('Usage', 'total used free')(100 * 1024**3, 70 * 1024**3, 1024**3)
        result = monitor.disk_status({'path': '/', 'critical_percent': 95, 'warning_percent': 85, 'minimum_free_gib': 2}, usage)
        self.assertEqual(result['level'], 'critical')


class ContainerReadiness(unittest.TestCase):
    def state(self, started='2026-12-02T10:00:00.123456789Z', health='starting'):
        return {'Status': 'running', 'StartedAt': started, 'Health': {'Status': health}}

    def test_recent_start_has_grace_but_expired_start_alerts_and_then_recovers(self):
        now = monitor.datetime.datetime(2026, 12, 2, 10, tzinfo=monitor.datetime.timezone.utc).timestamp()
        initial = monitor.container_status('fixture', self.state(), now + 60, 180)
        self.assertEqual(initial['level'], 'warning')
        self.assertIn('startup grace', initial['message'])
        messages, first = monitor.transitions({}, {'container:fixture': initial}, now + 60, 600)
        self.assertEqual(messages, [])
        expired = monitor.container_status('fixture', self.state(), now + 181, 180)
        messages, second = monitor.transitions(first, {'container:fixture': expired}, now + 181, 600)
        self.assertEqual(len(messages), 1)
        self.assertEqual(expired['level'], 'critical')
        ready = monitor.container_status('fixture', self.state(health='healthy'), now + 190, 180)
        messages, _ = monitor.transitions(second, {'container:fixture': ready}, now + 190, 600)
        self.assertIn('RECOVERED', messages[0])

    def test_restart_grace_does_not_send_false_recovery_or_erase_existing_incident(self):
        now = monitor.datetime.datetime(2026, 12, 2, 10, tzinfo=monitor.datetime.timezone.utc).timestamp()
        problem = monitor.container_status('fixture', self.state(health='unhealthy'), now, 180)
        _, before = monitor.transitions({}, {'container:fixture': problem}, now, 600)
        starting = monitor.container_status('fixture', self.state(), now + 60, 180)
        messages, during = monitor.transitions(before, {'container:fixture': starting}, now + 60, 600)
        self.assertEqual(messages, [])
        self.assertEqual(before, during)
        ready = monitor.container_status('fixture', self.state(health='healthy'), now + 90, 180)
        messages, _ = monitor.transitions(during, {'container:fixture': ready}, now + 90, 600)
        self.assertIn('RECOVERED', messages[0])

    def test_grace_does_not_hide_unhealthy_stopped_missing_or_invalid_start(self):
        now = monitor.datetime.datetime(2026, 12, 2, 10, tzinfo=monitor.datetime.timezone.utc).timestamp()
        for state in ({}, {'Status': 'exited'}, self.state(health='unhealthy'),
                      self.state(started='invalid'), self.state(started='2026-12-03T10:00:00Z'),
                      self.state(started='2026-12-02T10:00:00')):
            with self.subTest(state=state):
                self.assertEqual(monitor.container_status('fixture', state, now + 60, 180)['level'], 'critical')
        # Older configs retain immediate starting alerts when grace is absent.
        self.assertEqual(monitor.container_status('fixture', self.state(), now + 60)['level'], 'critical')
        at_boundary = monitor.container_status('fixture', self.state(started='2026-12-02T10:00:00Z'), now + 180, 180)
        self.assertEqual(at_boundary['level'], 'critical')

    def test_running_without_healthcheck_is_explicitly_limited_evidence(self):
        result = monitor.container_status('fixture', {'Status': 'running'}, 1000, 180)
        self.assertEqual(result['level'], 'ok')
        self.assertIn('no application healthcheck', result['message'])


class ApplicationProbes(unittest.TestCase):
    def test_http_requires_expected_status_and_keeps_ca_and_resolve(self):
        target = {'id': 'fixture', 'url': 'https://fixture.test/alive', 'expected_status': 200,
                  'resolve': 'fixture.test:443:127.0.0.1', 'ca_file': 'fixture.crt'}
        for code, exit_code, expected in [('200', 0, 'ok'), ('302', 0, 'critical'),
                                           ('503', 22, 'critical'), ('000', 60, 'critical')]:
            with self.subTest(code=code), patch.object(monitor, 'run', return_value=SimpleNamespace(
                    returncode=exit_code, stdout='\n' + code)) as run:
                self.assertEqual(monitor.http_status(target)['level'], expected)
                command = run.call_args.args[0]
                self.assertIn('--cacert', command)
                self.assertIn(target['resolve'], command)
                self.assertIn('--output', command)
                self.assertNotIn('--insecure', command)
                self.assertNotIn('--location', command)
                self.assertEqual(run.call_args.kwargs['timeout'], 7)

    def test_exact_body_matching_is_retained_including_empty_expected_body(self):
        for body, expected in [('ok', 'ok'), ('wrong', 'critical')]:
            with patch.object(monitor, 'run', return_value=SimpleNamespace(returncode=0, stdout=body + '\n200')):
                self.assertEqual(monitor.http_status({'id': 'fixture', 'url': 'https://fixture.test',
                                                      'expected': 'ok'})['level'], expected)
        with patch.object(monitor, 'run', return_value=SimpleNamespace(returncode=0, stdout='unexpected\n200')):
            self.assertEqual(monitor.http_status({'id': 'fixture', 'url': 'https://fixture.test',
                                                  'expected': ''})['level'], 'critical')

    def test_dns_checks_response_status_and_allowed_addresses(self):
        target = {'id': 'pihole', 'server': '127.0.0.1', 'port': 53, 'name': 'vault.home.arpa',
                  'expected_addresses': ['192.168.0.185', '100.89.74.43']}
        cases = [
            ('NOERROR', 'vault.home.arpa. 0 IN A 192.168.0.185', 0, 'ok'),
            ('NOERROR', 'vault.home.arpa. 0 IN A 100.89.74.43', 0, 'ok'),
            ('NOERROR', 'vault.home.arpa. 0 IN A 192.168.0.185\nvault.home.arpa. 0 IN A 203.0.113.9', 0, 'critical'),
            ('NOERROR', 'vault.home.arpa. 0 IN A 203.0.113.9', 0, 'critical'),
            ('NXDOMAIN', '', 0, 'critical'), ('SERVFAIL', '', 0, 'critical'),
            ('NOERROR', '', 0, 'critical'), ('NOERROR', '', 9, 'critical'),
        ]
        for status, answer, rc, expected in cases:
            with self.subTest(status=status, answer=answer), patch.object(monitor, 'run', return_value=SimpleNamespace(
                    returncode=rc, stdout=f';; ->>HEADER<<- opcode: QUERY, status: {status}, id: 1\n{answer}')) as run:
                self.assertEqual(monitor.dns_status(target)['level'], expected)
                self.assertIn('vault.home.arpa.', run.call_args.args[0])
                self.assertIn('+tries=1', run.call_args.args[0])
                self.assertEqual(run.call_args.kwargs['timeout'], 4)

    def test_recursive_dns_accepts_a_answer_without_pinning_public_ip(self):
        target = {'id': 'unbound', 'server': '127.0.0.1', 'port': 5335, 'name': 'example.com'}
        with patch.object(monitor, 'run', return_value=SimpleNamespace(returncode=0,
                stdout=';; status: NOERROR, id: 1\nexample.com. 300 IN A 93.184.215.14')):
            self.assertEqual(monitor.dns_status(target)['level'], 'ok')
        with patch.object(monitor, 'run', return_value=SimpleNamespace(returncode=0,
                stdout=';; status: NOERROR, id: 1\n;; flags: qr tc rd ra; QUERY: 1\nexample.com. 300 IN A 93.184.215.14')):
            self.assertEqual(monitor.dns_status(target)['level'], 'critical')

    def test_invalid_new_probe_settings_stop_before_checks(self):
        valid = {'dns': [{'id': 'pihole', 'server': '127.0.0.1', 'port': 53, 'name': 'vault.home.arpa'}]}
        monitor.validate_probe_config(valid)
        configs = [{'container_start_grace_seconds': True}, {'container_start_grace_seconds': -1},
                   {'http': [{'expected_status': 302}]}, {'dns': valid['dns'] * 2},
                   {'dns': [{**valid['dns'][0], 'name': '-bad.test'}]},
                   {'dns': [{**valid['dns'][0], 'port': True}]},
                   {'dns': [{**valid['dns'][0], 'expected_addresses': []}]}]
        for config in configs:
            with self.subTest(config=config), patch.object(monitor, 'run') as run, self.assertRaises(ValueError):
                monitor.collect(config, 1000)
            run.assert_not_called()

    def test_probe_timeout_is_isolated_and_raw_exception_is_not_exposed(self):
        config = {'disk': {'path': '/', 'warning_percent': 85, 'critical_percent': 95, 'minimum_free_gib': 2},
                  'containers': [], 'http': [{'id': 'fixture', 'url': 'https://fixture.test'}],
                  'dns': [{'id': 'fixture', 'server': '127.0.0.1', 'port': 53, 'name': 'example.com'}],
                  'backrest': {'container': 'missing'}}
        with patch.object(monitor, 'run', side_effect=[SimpleNamespace(returncode=0, stdout=''),
                subprocess.TimeoutExpired('PRIVATE-CREDENTIAL', 7),
                SimpleNamespace(returncode=0, stdout=';; status: NOERROR, id: 1\nexample.com. 300 IN A 192.0.2.1')]):
            results = monitor.collect(config, 1000)
        self.assertEqual(results['http:fixture']['level'], 'critical')
        self.assertEqual(results['dns:fixture']['level'], 'ok')
        self.assertNotIn('PRIVATE', json.dumps(results))


if __name__ == '__main__':
    unittest.main()
