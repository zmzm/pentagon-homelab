"""Offline delivery/recovery checks. No real Telegram or Docker calls."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

import monitor
import monitor_telegram as telegram
import verify_monitor_telegram as verify


CONFIG = {'enabled': True, 'credentials_file': 'telegram-private.json',
          'bot_id': '123456', 'chat_id': '654321'}
TOKEN = '123456:' + 'fixture_' * 4


class TelegramTransport(unittest.TestCase):
    def call(self, response, http_status=200):
        if isinstance(response, Exception):
            effect = response
        else:
            body = io.BytesIO(json.dumps(response).encode())
            effect = body if http_status == 200 else urllib.error.HTTPError(
                'https://api.telegram.org/bot' + TOKEN, http_status, 'private-error', {}, body)
        with patch.object(telegram.urllib.request, 'build_opener') as build:
            if isinstance(effect, Exception):
                build.return_value.open.side_effect = effect
            else:
                build.return_value.open.return_value = effect
            result = telegram.send(TOKEN, CONFIG['chat_id'], 'safe summary')
        return result, build.return_value.open.call_args.args[0]

    def test_confirmed_send_has_fixed_endpoint_destination_and_html_mode(self):
        result, request = self.call({'ok': True, 'result': {
            'message_id': 7, 'chat': {'id': 654321, 'type': 'private'}}})
        self.assertEqual(result, ('confirmed', 0))
        self.assertEqual(request.full_url, 'https://api.telegram.org/bot' + TOKEN + '/sendMessage')
        self.assertEqual(json.loads(request.data), {
            'chat_id': '654321', 'text': 'safe summary', 'parse_mode': 'HTML',
            'link_preview_options': {'is_disabled': True}, 'protect_content': True})

    def test_only_explicit_rate_rejection_is_retryable(self):
        for status in (200, 429):
            result, _ = self.call({'ok': False, 'error_code': 429,
                                  'parameters': {'retry_after': 900}}, status)
            self.assertEqual(result, ('rate_limited', 900))
        for status in (400, 401, 403):
            result, _ = self.call({'ok': False, 'error_code': status}, status)
            self.assertEqual(result, ('blocked', 0))

    def test_timeout_redirect_server_error_and_malformed_results_are_uncertain(self):
        fixtures = [(TimeoutError(TOKEN), 200), ({'ok': False, 'error_code': 500}, 500),
                    ({'ok': False, 'error_code': 408}, 408), ({}, 302), ([], 200),
                    ({'ok': True, 'result': None}, 200),
                    ({'ok': True, 'result': {'message_id': 1, 'chat': {'id': 999}}}, 200),
                    ({'ok': False, 'error_code': 429, 'parameters': {'retry_after': True}}, 429)]
        for response, status in fixtures:
            with self.subTest(response=response, status=status):
                self.assertEqual(self.call(response, status)[0], ('uncertain', 0))
        self.assertIsNone(telegram.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://evil.test'))


class TelegramState(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'telegram.json'
        self.state = telegram.load_state(self.path, CONFIG)
        telegram.enqueue(self.state, ['CRITICAL [disk] PRIVATE-TEXT ' + TOKEN], {}, 1000)
        monitor.save_state(self.path, self.state)

    def deliver(self, outcome, now=1000, state=None):
        with patch.object(telegram, 'send', return_value=outcome) as send:
            telegram.deliver(state or self.state, self.path, TOKEN, now, monitor.save_state)
        return send

    def test_projection_omits_secrets_urls_paths_and_arbitrary_keys(self):
        messages = [f'CRITICAL [{key}] {TOKEN} https://private.test /private/path password=hunter2'
                    for key in ('disk', 'container:PRIVATE-NAME', 'http:PRIVATE-NAME', 'PRIVATE-NAME')]
        telegram.enqueue(self.state, messages, {'disk': {'level': 'critical',
                                                       'last_notified': 5, 'message': TOKEN}}, 1000)
        text = telegram.message_text(self.state['pending'][-1])
        for secret in (TOKEN, 'PRIVATE', 'https:', '/private', 'hunter2'):
            self.assertNotIn(secret, text)
        self.assertNotIn(TOKEN, json.dumps(self.state))
        self.assertLess(len(text), 4096)
        self.assertTrue(telegram.valid_summary(self.state['pending'][-1]['summary']))

    def test_html_groups_severities_in_priority_order_with_icons_and_hidden_reference(self):
        telegram.enqueue(self.state, ['WARNING [http:private] private',
                                     'RECOVERED [backup] private',
                                     'CRITICAL [disk] private',
                                     'CRITICAL [container:private] private',
                                     'CRITICAL [container:other] private'], {}, 1000)
        text = telegram.message_text(self.state['pending'][-1])
        self.assertIn('🏠 <b>Homelab monitor</b>', text)
        self.assertIn('🚨 <b>Critical · 3 checks</b>', text)
        self.assertIn('🐳 Containers × 2', text)
        self.assertIn('⚠️ <b>Warning · 1 check</b>', text)
        self.assertIn('✅ <b>Recovered · 1 check</b>', text)
        self.assertEqual(text.count('<blockquote>'), 3)
        self.assertLess(text.index('Critical'), text.index('Warning'))
        self.assertLess(text.index('Warning'), text.index('Recovered'))
        self.assertIn('<tg-spoiler>Reference: ', text)
        self.assertNotIn('private', text)

    def test_html_escapes_reference_and_rejects_injected_summary(self):
        item = {**self.state['pending'][0], 'id': '<b>unsafe&reference</b>'}
        self.assertIn('&lt;b&gt;unsafe&amp;reference&lt;/b&gt;', telegram.message_text(item))
        item['summary'] = 'CRITICAL: <a href="https://private.test">Disk space</a> (1)'
        with self.assertRaises(ValueError):
            telegram.message_text(item)

    def test_details_use_fixed_names_reasons_and_actions_without_raw_messages(self):
        checks = {'http:vaultwarden': {'reason': 'http_failed'},
                  'dns:pihole': {'reason': 'dns_answer'},
                  'container:caddy': {'reason': 'container_starting'}}
        checks = {key: {**value, 'level': 'critical', 'last_notified': 1000} for key, value in checks.items()}
        messages = [f'CRITICAL [{key}] {TOKEN} https://private.test /private/path' for key in checks]
        messages.append('CRITICAL [http:PRIVATE-NAME] private')
        telegram.enqueue(self.state, messages, checks, 1000)
        item = self.state['pending'][-1]
        text = telegram.message_text(item)
        self.assertIn('Vaultwarden HTTP: Expected HTTP response was not received', text)
        self.assertIn('Check Caddy, the application and its TLS certificate.', text)
        self.assertIn('Pi-hole local DNS: DNS answer is missing or unexpected', text)
        self.assertIn('caddy: Container readiness did not complete', text)
        for secret in (TOKEN, 'PRIVATE', 'https:', '/private'):
            self.assertNotIn(secret, text)
        self.assertEqual(len(item['details']), 3)
        self.assertTrue(telegram.valid_details(item['details']))

    def test_unknown_reason_is_generic_and_recovery_has_no_repair_instruction(self):
        for reason in (TOKEN, ['not-a-code'], 'recovered'):
            telegram.enqueue(self.state, ['CRITICAL [http:vaultwarden] private'],
                             {'http:vaultwarden': {'reason': reason, 'level': 'critical', 'last_notified': 1000}}, 1000)
            text = telegram.message_text(self.state['pending'][-1])
            self.assertIn('Health check reported a problem', text)
            self.assertNotIn(TOKEN, text)
        telegram.enqueue(self.state, ['RECOVERED [http:vaultwarden] private'], {}, 1001)
        text = telegram.message_text(self.state['pending'][-1])
        self.assertIn('Vaultwarden HTTP: Check is passing again', text)
        self.assertNotIn('Check Caddy', text)

    def test_gateway_health_incident_survives_queue_reload_and_recovers(self):
        name = 'personal-agent-pentagon-gateway-1'
        key = 'container:' + name
        config = json.loads((Path(__file__).resolve().parents[1] / 'monitoring/config.json').read_text())
        now = monitor.datetime.datetime(2026, 12, 5, tzinfo=monitor.datetime.timezone.utc).timestamp()
        previous = {}
        # Exercise the configured inspect inventory, not just the formatter.
        for state, reason in [({}, 'container_stopped'),
                              ({'Status': 'exited'}, 'container_stopped'),
                              ({'Status': 'running', 'Health': {'Status': 'unhealthy'}}, 'container_unhealthy'),
                              ({'Status': 'running', 'Health': {'Status': 'healthy'}}, 'container_running')]:
            with self.subTest(state=state):
                rows = [{'name': '/' + entry, 'state': state if entry == name else {'Status': 'running'},
                         'networks': {}} for entry in config['containers'] if entry != name or state]
                process = SimpleNamespace(stdout='\n'.join(json.dumps(row) for row in rows),
                                          returncode=0 if state else 1)
                with patch.object(monitor, 'run', return_value=process), \
                     patch.object(monitor, 'filesystem_status', return_value={'level': 'ok'}):
                    results = monitor.collect({'disk': config['disk'], 'containers': config['containers'],
                                               'container_start_grace_seconds': config['container_start_grace_seconds'],
                                               'http': [], 'backrest': {'container': 'missing'}}, now)
                result = results[key]
                self.assertEqual(result['reason'], reason)
                self.assertEqual(result['level'], 'ok' if reason == 'container_running' else 'critical')
                messages, previous = monitor.transitions(previous, {key: result}, now, 600)
                telegram.enqueue(self.state, messages, previous, now)
                monitor.save_state(self.path, self.state)
                self.state = telegram.load_state(self.path, CONFIG)
                now += 1
        # Missing -> stopped -> unhealthy stays one incident; healthy resolves it.
        items = self.state['pending'][1:]  # Keep the pre-existing disk item readable.
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['details'], [{'key': key, 'level': 'CRITICAL', 'reason': 'container_stopped'}])
        self.assertEqual(items[1]['details'], [{'key': key, 'level': 'RECOVERED', 'reason': 'recovered'}])
        self.assertIn('Personal agent gateway: Check is passing again', telegram.message_text(items[1]))
        self.assertNotIn(name, telegram.message_text(items[0]))

    def test_legacy_queue_and_new_details_load_without_replaying_interrupted_sends(self):
        legacy = self.state['pending'][0]
        legacy.pop('details', None)
        telegram.enqueue(self.state, ['CRITICAL [dns:pihole] private'],
                         {'dns:pihole': {'reason': 'dns_failed', 'level': 'critical', 'last_notified': 1001}}, 1001)
        self.state['pending'][-1]['status'] = 'sending'
        monitor.save_state(self.path, self.state)
        loaded = telegram.load_state(self.path, CONFIG)
        self.assertNotIn('details', loaded['pending'][0])
        self.assertIn('Disk space', telegram.message_text(loaded['pending'][0]))
        self.assertEqual(loaded['pending'][-1]['status'], 'uncertain')
        self.assertIn('Service endpoints', loaded['pending'][-1]['summary'])
        self.assertIn('Pi-hole local DNS', telegram.message_text(loaded['pending'][-1]))
        with patch.object(telegram, 'send', return_value=('confirmed', 0)) as send:
            telegram.deliver(loaded, self.path, TOKEN, 1002, monitor.save_state)
            telegram.deliver(loaded, self.path, TOKEN, 1003, monitor.save_state)
        self.assertEqual(send.call_count, 1)  # Only the legacy queued item.
        self.assertEqual(loaded['pending'][0]['status'], 'uncertain')

    def test_loaded_detail_injection_is_rejected(self):
        for key, reason in [('http:PRIVATE-NAME', 'http_failed'),
                            ('http:vaultwarden', TOKEN)]:
            self.state['pending'][0]['details'] = [{'key': key, 'reason': reason, 'level': 'CRITICAL'}]
            monitor.save_state(self.path, self.state)
            with self.assertRaises(ValueError):
                telegram.load_state(self.path, CONFIG)

    def test_details_are_bounded_and_do_not_make_full_inventory_undeliverable(self):
        keys = list(telegram.CHECK_LABELS)
        messages = [f'{level} [{key}] private' for level, _, _ in telegram.SEVERITIES for key in keys]
        telegram.enqueue(self.state, messages, {}, 1000)
        item = self.state['pending'][-1]
        text = telegram.message_text(item)
        self.assertEqual(len(item['details']), telegram.MAX_DETAILS)
        self.assertIn('Additional checks', text)
        self.assertLessEqual(len(text.encode('utf-16-le')) // 2, 4096)

    def test_timestamp_uses_warsaw_daylight_saving_and_test_title_is_explicit(self):
        import datetime
        item = self.state['pending'][0]
        for month, offset, zone in ((1, '13:00', 'CET'), (7, '14:00', 'CEST')):
            item['created_at'] = datetime.datetime(2026, month, 1, 12, tzinfo=datetime.timezone.utc).timestamp()
            self.assertIn(offset + ' ' + zone, telegram.message_text(item))
        telegram.enqueue(self.state, ['CRITICAL [delivery-test] private'], {}, 1000)
        self.assertIn('🧪 <b>Homelab monitor · Test</b>', telegram.message_text(self.state['pending'][-1]))

    def test_claim_precedes_send_and_success_is_not_repeated(self):
        def send(*args):
            stored = json.loads(self.path.read_text())['pending'][0]
            self.assertEqual(stored['status'], 'sending')
            self.assertEqual(stored['attempts'], 1)
            return 'confirmed', 0
        with patch.object(telegram, 'send', side_effect=send) as dispatch:
            telegram.deliver(self.state, self.path, TOKEN, 1000, monitor.save_state)
            telegram.deliver(telegram.load_state(self.path, CONFIG), self.path, TOKEN, 1001, monitor.save_state)
        self.assertEqual(dispatch.call_count, 1)
        self.assertEqual(json.loads(self.path.read_text())['pending'], [])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_failed_claim_does_not_dispatch(self):
        with patch.object(telegram, 'send') as send:
            with self.assertRaises(OSError):
                telegram.deliver(self.state, self.path, TOKEN, 1000,
                                 lambda *args: (_ for _ in ()).throw(OSError()))
        send.assert_not_called()

    def test_lost_success_persistence_becomes_uncertain_after_restart(self):
        def save(path, state):
            if not state['pending']:
                raise OSError('disk failure after remote acceptance')
            monitor.save_state(path, state)
        with patch.object(telegram, 'send', return_value=('confirmed', 0)):
            with self.assertRaises(OSError):
                telegram.deliver(self.state, self.path, TOKEN, 1000, save)
        restored = telegram.load_state(self.path, CONFIG)
        self.assertEqual(restored['pending'][0]['status'], 'uncertain')
        self.deliver(('confirmed', 0), state=restored).assert_not_called()

    def test_timeout_is_held_but_new_recovery_can_deliver(self):
        self.deliver(('uncertain', 0))
        restored = telegram.load_state(self.path, CONFIG)
        self.deliver(('confirmed', 0), state=restored).assert_not_called()
        telegram.enqueue(restored, ['RECOVERED [disk] private detail'], {}, 1001)
        self.deliver(('confirmed', 0), state=restored).assert_called_once()
        self.assertEqual(len(restored['pending']), 1)
        self.assertEqual(restored['pending'][0]['status'], 'uncertain')

    def test_429_delay_and_three_attempt_budget_survive_restart(self):
        item_id = self.state['pending'][0]['id']
        self.deliver(('rate_limited', 900))
        for attempt in (2, 3):
            self.state = telegram.load_state(self.path, CONFIG)
            item = self.state['pending'][0]
            self.assertEqual(item['id'], item_id)
            self.assertGreaterEqual(item['retry_at'], 1900)
            self.deliver(('confirmed', 0), now=item['retry_at'] - 1).assert_not_called()
            self.deliver(('rate_limited', 900), now=item['retry_at'])
            self.assertEqual(item['attempts'], attempt)
        self.assertEqual(item['status'], 'blocked')
        self.deliver(('confirmed', 0), now=100000).assert_not_called()

    def test_wrong_destination_corrupt_state_and_injected_body_fail_closed(self):
        with self.assertRaises(ValueError):
            telegram.load_state(self.path, {**CONFIG, 'chat_id': '999'})
        self.state['pending'][0]['summary'] = TOKEN
        monitor.save_state(self.path, self.state)
        with self.assertRaises(ValueError):
            telegram.load_state(self.path, CONFIG)
        self.path.write_text('not json')
        with self.assertRaises(ValueError):
            telegram.load_state(self.path, CONFIG)

    def test_oversized_and_non_json_responses_are_uncertain(self):
        for raw in (b'x' * 65537, b'not json'):
            with patch.object(telegram.urllib.request, 'build_opener') as build:
                build.return_value.open.return_value = io.BytesIO(raw)
                self.assertEqual(telegram.send(TOKEN, CONFIG['chat_id'], 'summary'), ('uncertain', 0))
    def test_queue_limit_preserves_previous_reminder_state(self):
        self.state['pending'] *= telegram.MAX_PENDING
        with self.assertRaises(RuntimeError):
            telegram.enqueue(self.state, ['CRITICAL [disk] problem'], {'disk': {}}, 1000)
        self.assertEqual(self.state['checks'], {})


class TelegramConfiguration(unittest.TestCase):
    def test_private_env_resolves_ids_without_mutating_tracked_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'telegram.env'
            path.write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_BOT_ID=123456\nTELEGRAM_CHAT_ID=654321\n')
            path.chmod(0o600)
            config = {'enabled': True, 'credentials_file': 'telegram.env'}
            self.assertEqual(telegram.resolve_config(config, root),
                             {**config, 'bot_id': '123456', 'chat_id': '654321'})
            self.assertEqual(set(config), {'enabled', 'credentials_file'})
            self.assertEqual(telegram.load_credentials(path, '123456'), TOKEN)

    def test_private_id_validation_and_duplicate_rejection(self):
        fixtures = ['TELEGRAM_BOT_ID=123456\n',
                    'TELEGRAM_BOT_ID=123456\nTELEGRAM_CHAT_ID=-100123\n',
                    'TELEGRAM_BOT_ID=123456\nTELEGRAM_CHAT_ID=*\n',
                    'TELEGRAM_BOT_ID=123456\nTELEGRAM_CHAT_ID=654321\nTELEGRAM_CHAT_ID=999\n']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'telegram.env'
            for raw in fixtures:
                with self.subTest(raw=raw):
                    path.write_text('TELEGRAM_BOT_TOKEN=' + TOKEN + '\n' + raw)
                    path.chmod(0o600)
                    with self.assertRaises(ValueError):
                        telegram.resolve_config({'enabled': True, 'credentials_file': 'telegram.env'}, root)

    def test_disabled_and_legacy_explicit_id_config_do_not_require_private_id_fields(self):
        root = Path('/unused')
        self.assertEqual(telegram.resolve_config({'enabled': False}, root), {'enabled': False})
        self.assertEqual(telegram.resolve_config(CONFIG, root), CONFIG)

    def test_env_credentials_support_literal_tokens_and_quotes_without_expansion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'telegram.env'
            for value in (TOKEN, '"' + TOKEN + '"', "'" + TOKEN + "'"):
                path.write_text('# Notification bot\n\nTELEGRAM_BOT_TOKEN=' + value + '\n')
                path.chmod(0o600)
                self.assertEqual(telegram.load_credentials(path, '123456'), TOKEN)
                with self.assertRaises(ValueError):
                    telegram.load_credentials(path, '999')

    def test_env_credentials_reject_duplicates_shell_content_and_invalid_values(self):
        fixtures = ['', 'TELEGRAM_BOT_TOKEN=', 'OTHER_KEY=' + TOKEN,
                    'TELEGRAM_BOT_TOKEN=' + TOKEN + '\nTELEGRAM_BOT_TOKEN=' + TOKEN,
                    'TELEGRAM_BOT_TOKEN="' + TOKEN,
                    'TELEGRAM_BOT_TOKEN=$(cat /private/file)',
                    'TELEGRAM_BOT_TOKEN=' + TOKEN + '; touch /tmp/unexpected',
                    'TELEGRAM_BOT_TOKEN=' + TOKEN + '\n' + '#' * 4096]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'telegram.env'
            for value in fixtures:
                with self.subTest(value=value):
                    path.write_text(value)
                    path.chmod(0o600)
                    with self.assertRaises(ValueError):
                        telegram.load_credentials(path, '123456')

    def test_recipient_must_be_single_positive_private_id_and_enabled_boolean(self):
        for field, value in [('chat_id', '-100123'), ('chat_id', '@owner'), ('chat_id', '*'),
                             ('chat_id', ['123']), ('bot_id', ''), ('enabled', 'false')]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                telegram.validate_config({**CONFIG, field: value})

    def test_credentials_are_private_regular_files_bound_to_bot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'private.json'
            path.write_text(json.dumps({'bot_token': TOKEN}))
            path.chmod(0o600)
            self.assertEqual(telegram.load_credentials(path, '123456'), TOKEN)
            with self.assertRaises(ValueError):
                telegram.load_credentials(path, '999')
            path.chmod(0o644)
            with self.assertRaises(PermissionError):
                telegram.load_credentials(path, '123456')
            link = Path(directory) / 'symlink'
            link.symlink_to(path)
            with self.assertRaises(OSError):
                telegram.load_credentials(link, '123456')
            fifo = Path(directory) / 'pipe'
            monitor.os.mkfifo(fifo, 0o600)
            with self.assertRaises(PermissionError):
                telegram.load_credentials(fifo, '123456')


class MonitorIntegration(unittest.TestCase):
    def test_private_ids_match_retained_state_without_resending(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'telegram.env'
            path.write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_BOT_ID=123456\nTELEGRAM_CHAT_ID=654321\n')
            path.chmod(0o600)
            state = telegram.load_state(root / 'telegram.json', CONFIG)
            state['checks'] = {'disk': {'level': 'critical', 'last_notified': 1000}}
            monitor.save_state(root / 'telegram.json', state)
            config = {'reminder_hours': 6, 'notification': {'telegram': {
                'enabled': True, 'credentials_file': 'telegram.env'}}}
            with patch.object(monitor, 'ROOT', root), patch.object(telegram, 'send') as send, \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(monitor.telegram_notifications(config,
                    {'disk': {'level': 'critical', 'message': 'private'}}, root, 1001), 0)
            send.assert_not_called()
            self.assertEqual(telegram.load_state(root / 'telegram.json', CONFIG)['checks'], state['checks'])

    def test_alert_reminder_and_recovery_use_telegram_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = {'reminder_hours': 6, 'notification': {
                'type': 'journal', 'telegram': CONFIG}}
            (root / CONFIG['credentials_file']).write_text(json.dumps({'bot_token': TOKEN}))
            (root / CONFIG['credentials_file']).chmod(0o600)
            problem = {'disk': {'level': 'critical', 'message': 'PRIVATE ' + TOKEN}}
            recovery = {'disk': {'level': 'ok', 'message': 'PRIVATE recovery'}}
            output = io.StringIO()
            with patch.object(monitor, 'ROOT', root), contextlib.redirect_stdout(output), \
                 patch.object(monitor, 'collect', side_effect=[problem, problem, problem, recovery]), \
                 patch.object(monitor.time, 'time', side_effect=[1000, 1001, 23000, 23001]), \
                 patch.object(telegram, 'send', return_value=('confirmed', 0)) as send:
                for _ in range(4):
                    self.assertEqual(monitor.run_monitor(config, root), 0)
            self.assertEqual(send.call_count, 3)
            self.assertIn('✅ <b>Recovered', send.call_args.args[2])
            self.assertIn('💾 Disk space', send.call_args.args[2])
            self.assertNotIn(TOKEN, str(send.call_args_list[0].args[2]))
            self.assertEqual(json.loads((root / 'state.json').read_text())['pending'], [])

    def test_journal_mode_delivers_telegram_without_matrix_credentials_and_retains_old_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = {'reminder_hours': 6, 'notification': {
                'type': 'journal', 'telegram': CONFIG}}
            (root / CONFIG['credentials_file']).write_text(json.dumps({'bot_token': TOKEN}))
            (root / CONFIG['credentials_file']).chmod(0o600)
            pending = [{'transaction_id': 'retained-matrix-id', 'body': 'Old Matrix alert'}]
            monitor.save_state(root / 'state.json', {'checks': {}, 'pending': pending})
            problem = {'disk': {'level': 'critical', 'message': 'private problem'}}
            recovery = {'disk': {'level': 'ok', 'message': 'private recovery'}}
            with patch.object(monitor, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()), \
                 patch.object(monitor, 'collect', side_effect=[problem, problem, recovery]), \
                 patch.object(monitor.time, 'time', side_effect=[1000, 1001, 1002]), \
                 patch.object(telegram, 'send', return_value=('confirmed', 0)) as send:
                for _ in range(3):
                    self.assertEqual(monitor.run_monitor(config, root), 0)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(json.loads((root / 'state.json').read_text())['pending'], pending)
            self.assertEqual(json.loads((root / 'telegram.json').read_text())['pending'], [])

    def test_bad_telegram_configuration_keeps_journal_and_logs_no_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = {'reminder_hours': 6, 'notification': {
                'type': 'journal',
                'telegram': {**CONFIG, 'chat_id': TOKEN}}}
            output = io.StringIO()
            with patch.object(monitor, 'ROOT', root), contextlib.redirect_stdout(output), \
                 patch.object(monitor, 'collect', return_value={'disk': {'level': 'critical', 'message': 'problem'}}), \
                 patch.object(telegram, 'send') as send:
                self.assertEqual(monitor.run_monitor(config, root), 1)
            send.assert_not_called()
            self.assertNotIn(TOKEN, output.getvalue())

    def test_disabled_telegram_creates_no_state_or_requests(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(telegram, 'send') as send:
            self.assertEqual(monitor.telegram_notifications(
                {'notification': {}}, {}, Path(directory), 1000), 0)
            send.assert_not_called()
            self.assertFalse((Path(directory) / 'telegram.json').exists())

    def test_full_queue_drains_without_advancing_unsaved_reminder_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'telegram.json'
            state = telegram.load_state(path, CONFIG)
            for _ in range(telegram.MAX_PENDING):
                telegram.enqueue(state, ['CRITICAL [disk] problem'], {}, 1000)
            monitor.save_state(path, state)
            config = {'reminder_hours': 6, 'notification': {'telegram': CONFIG}}
            with patch.object(telegram, 'load_credentials', return_value=TOKEN), \
                 patch.object(telegram, 'send', return_value=('confirmed', 0)), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(monitor.telegram_notifications(config,
                    {'disk': {'level': 'critical', 'message': 'problem'}}, root, 1001), 1)
            retained = telegram.load_state(path, CONFIG)
            self.assertEqual(len(retained['pending']), telegram.MAX_PENDING - 1)
            self.assertEqual(retained['checks'], {})

    def test_check_mode_does_not_create_state_or_send_even_when_telegram_enabled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps({'notification': {'type': 'journal', 'telegram': CONFIG}}))
            state_dir = root / 'unused-state'
            with patch('sys.argv', ['monitor.py', '--check', '--config', str(config_path),
                                    '--state-dir', str(state_dir)]), \
                 patch.object(monitor, 'collect', return_value={'disk': {'level': 'ok', 'message': 'healthy'}}), \
                 patch.object(telegram, 'send') as send, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(monitor.main(), 0)
            send.assert_not_called()
            self.assertFalse(state_dir.exists())

    def test_overlapping_monitor_invocation_stops_before_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps({'notification': {'type': 'journal'}}))
            with (root / 'monitor.lock').open('a') as lock:
                monitor.fcntl.flock(lock, monitor.fcntl.LOCK_EX | monitor.fcntl.LOCK_NB)
                with patch('sys.argv', ['monitor.py', '--config', str(config_path), '--state-dir', str(root)]), \
                     patch.object(monitor, 'collect') as collect, self.assertRaises(BlockingIOError):
                    monitor.main()
                collect.assert_not_called()


class SyntheticAlertCommand(unittest.TestCase):
    def test_command_reads_private_ids_with_no_ids_in_staged_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps({'reminder_hours': 6, 'notification': {'telegram': {
                'enabled': True, 'credentials_file': 'telegram.env'}}}))
            env_path = root / 'telegram.env'
            env_path.write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_BOT_ID=123456\nTELEGRAM_CHAT_ID=654321\n')
            env_path.chmod(0o600)
            with patch('sys.argv', ['verify', '--config', str(config_path), '--state-dir',
                                   str(root / 'telegram-test-private-ids'), '--phase', 'problem']), \
                 patch.object(monitor, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()), \
                 patch.object(telegram, 'send', return_value=('confirmed', 0)) as send:
                self.assertEqual(verify.main(), 0)
            self.assertEqual(send.call_args.args[:2], (TOKEN, '654321'))

    def test_isolated_problem_repeat_and_recovery_are_labeled_and_do_not_collect(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps({'reminder_hours': 6, 'notification': {'telegram': CONFIG}}))
            (root / CONFIG['credentials_file']).write_text(json.dumps({'bot_token': TOKEN}))
            (root / CONFIG['credentials_file']).chmod(0o600)
            test_dir = root / 'telegram-test-fixture'
            argv = ['verify', '--config', str(config_path), '--state-dir', str(test_dir), '--phase']
            with patch.object(monitor, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()), \
                 patch.object(telegram, 'send', return_value=('confirmed', 0)) as send, \
                 patch.object(monitor, 'collect') as collect:
                for phase in ('problem', 'problem', 'recovery'):
                    with patch('sys.argv', argv + [phase]):
                        self.assertEqual(verify.main(), 0)
            collect.assert_not_called()
            self.assertEqual(send.call_count, 2)
            self.assertIn('🚨 <b>Critical', send.call_args_list[0].args[2])
            self.assertIn('✅ <b>Recovered', send.call_args_list[1].args[2])
            self.assertTrue(all('🧪 TEST delivery' in call.args[2] for call in send.call_args_list))
            self.assertFalse((root / 'state.json').exists())

    def test_production_state_path_is_rejected(self):
        with patch('sys.argv', ['verify', '--config', '/unused', '--state-dir',
                               '/var/lib/homelab-monitor', '--phase', 'problem']), \
             patch.object(telegram, 'send') as send, self.assertRaises(ValueError):
            verify.main()
        send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
