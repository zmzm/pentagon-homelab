"""Outbound monitoring summaries with allowlisted names, reasons and next steps."""
import datetime
import html
import json
import math
import os
import random
import re
import stat
import urllib.error
import urllib.request
import uuid
from zoneinfo import ZoneInfo

MAX_PENDING = 100
MAX_ATTEMPTS = 3
LABELS = {'disk': 'Disk space', 'backup': 'Backups',
          'backup:recovery': 'Recovery verification',
          'docker': 'Container engine', 'delivery-test': 'TEST delivery'}
STATUSES = {'queued', 'sending', 'uncertain', 'blocked'}
SEVERITIES = (('CRITICAL', '🚨', 'Critical'), ('WARNING', '⚠️', 'Warning'),
              ('RECOVERED', '✅', 'Recovered'))
CATEGORY_ICONS = {'Disk space': '💾', 'Backups': '🗄️', 'Database backup': '🗃️',
                  'Recovery verification': '🛟', 'Container engine': '🐳',
                  'Containers': '🐳', 'Service endpoints': '🌐',
                  'Health check': '🩺', 'TEST delivery': '🧪'}
# Only these operator-approved names can leave the host automatically. Unknown
# source keys keep category-only summaries; raw check messages are never copied.
CHECK_LABELS = {
    **LABELS,
    'memory': 'Host memory',
    'smart': 'Drive health',
    **{'container:' + name: name for name in (
        'caddy', 'unbound', 'pihole', 'pihole-adapter', 'homepage', 'portainer',
        'vaultwarden', 'backrest', 'cloudflared', 'watchtower')},
    'container:personal-agent-pentagon-gateway-1': 'Personal agent gateway',
    'http:vaultwarden': 'Vaultwarden HTTP', 'http:backrest': 'Backrest HTTP',
    'dns:pihole': 'Pi-hole local DNS', 'dns:unbound': 'Unbound recursive DNS',
}
REASONS = {
    'problem': 'Health check reported a problem', 'check_failed': 'Check could not complete',
    'container_stopped': 'Container is stopped, missing or unavailable',
    'container_starting': 'Container readiness did not complete within startup grace',
    'container_unhealthy': 'Docker healthcheck is unhealthy',
    'http_failed': 'Expected HTTP response was not received',
    'dns_failed': 'DNS query failed', 'dns_answer': 'DNS answer is missing or unexpected',
    'mount_missing': 'Required filesystem mount is missing or unexpected',
    'disk_capacity': 'Filesystem byte capacity threshold reached',
    'inode_capacity': 'Filesystem inode capacity threshold reached',
    'memory_low': 'Available RAM is at or below the configured threshold',
    'smart_failed': 'SMART reports failing drive health',
    'smart_ok': 'SMART drive health passed',
    'recovered': 'Check is passing again',
}
MAX_DETAILS = 8


def next_step(key):
    if key.startswith('disk:'):
        return 'Check the required mount, free space and inode usage.'
    if key.startswith('container:') or key == 'docker':
        return 'Check container state and its local health log.'
    if key.startswith('http:'):
        return 'Check Caddy, the application and its TLS certificate.'
    if key.startswith('dns:'):
        return 'Check the resolver, DNS records and upstream connectivity.'
    return {'disk': 'Check the required mount, free space and inode usage.',
            'memory': 'Inspect memory pressure and the largest processes on the host.',
            'smart': 'Inspect SMART locally and verify an independent backup.',
            'backup': 'Inspect the latest real backup in Backrest.',
            'backup:recovery': 'Inspect the private recovery verification log.',
            'delivery-test': 'Inspect the isolated delivery test.'}[key]


def valid_details(value):
    return isinstance(value, list) and 0 < len(value) <= MAX_DETAILS and all(
        isinstance(row, dict) and set(row) == {'key', 'level', 'reason'}
        and isinstance(row['key'], str) and row['key'] in CHECK_LABELS
        and isinstance(row['reason'], str) and row['reason'] in REASONS
        and row['level'] in ('CRITICAL', 'WARNING', 'RECOVERED')
        and (row['reason'] == 'recovered') == (row['level'] == 'RECOVERED')
        for row in value)


def project_details(messages, checks):
    rows = []
    for message in messages:
        match = re.match(r'^(CRITICAL|WARNING|RECOVERED) \[([^\]\n]+)\] ', message)
        if not match:
            raise ValueError('Invalid alert transition')
        level, key = match.groups()
        if key not in CHECK_LABELS:
            continue
        reason = checks.get(key, {}).get('reason', 'problem')
        if level == 'RECOVERED':
            reason = 'recovered'
        elif not isinstance(reason, str) or reason not in REASONS or reason == 'recovered':
            reason = 'problem'
        rows.append({'key': key, 'level': level, 'reason': reason})
        if len(rows) == MAX_DETAILS:
            break
    return rows


class QueueFull(RuntimeError):
    pass


def validate_config(config):
    if not isinstance(config, dict) or type(config.get('enabled')) is not bool:
        raise ValueError('Invalid Telegram configuration')
    if not config['enabled']:
        return
    for key in ('bot_id', 'chat_id'):
        if (not isinstance(config.get(key), str) or not re.fullmatch(r'[1-9][0-9]{0,15}', config[key])
                or int(config[key]) >= 2 ** 52):
            raise ValueError('Telegram requires one numeric bot and private recipient')
    if not isinstance(config.get('credentials_file'), str) or not config['credentials_file']:
        raise ValueError('Telegram credentials file is required')


def private_settings(path):
    # O_NOFOLLOW also rejects a symlink at the credential boundary.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor) as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
            raise PermissionError('Telegram credentials must be private and owned by the runner')
        raw = source.read(4097)
    if len(raw) > 4096:
        raise ValueError('Telegram credential file is too large')
    if path.suffix == '.env':
        values = env_values(raw)
        return {'bot_token': values.get('TELEGRAM_BOT_TOKEN'),
                'bot_id': values.get('TELEGRAM_BOT_ID'), 'chat_id': values.get('TELEGRAM_CHAT_ID')}
    else:
        # Retain the original JSON credential contract for existing installations.
        credentials = json.loads(raw)
        if not isinstance(credentials, dict):
            raise ValueError('Invalid Telegram credential file')
        return credentials


def load_credentials(path, bot_id):
    token = private_settings(path).get('bot_token')
    if not isinstance(token, str) or not re.fullmatch(re.escape(bot_id) + r':[A-Za-z0-9_-]{20,100}', token):
        raise ValueError('Telegram token does not match the configured bot')
    return token


def env_values(raw):
    """Read literal monitoring settings without executing shell content."""
    values = {}
    allowed = {'TELEGRAM_BOT_TOKEN', 'TELEGRAM_BOT_ID', 'TELEGRAM_CHAT_ID'}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        key = key.strip()
        if not separator or key not in allowed or key in values:
            raise ValueError('Unexpected or duplicate Telegram setting')
        value = value.strip()
        if value.startswith(('"', "'")):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError('Invalid quoted Telegram token')
            value = value[1:-1]
        values[key] = value
    return values


def env_token(raw):
    return env_values(raw).get('TELEGRAM_BOT_TOKEN')


def resolve_config(config, root):
    if not isinstance(config, dict) or type(config.get('enabled')) is not bool:
        raise ValueError('Invalid Telegram configuration')
    resolved = dict(config)
    if resolved['enabled'] and any(key not in resolved for key in ('bot_id', 'chat_id')):
        path = resolved.get('credentials_file')
        if not isinstance(path, str) or not path:
            raise ValueError('Telegram credentials file is required')
        settings = private_settings(root / path)
        for key in ('bot_id', 'chat_id'):
            if key not in resolved:
                resolved[key] = settings.get(key)
    validate_config(resolved)
    return resolved


def summary(messages):
    """Project into fixed labels, ignoring all free text, URLs, names and errors."""
    counts = {}
    for message in messages:
        match = re.match(r'^(CRITICAL|WARNING|RECOVERED) \[([^\]\n]+)\] ', message)
        if not match:
            raise ValueError('Invalid alert transition')
        level, key = match.groups()
        label = LABELS.get(key, 'Disk space' if key.startswith('disk:') else
                           'Containers' if key.startswith('container:') else
                           'Service endpoints' if key.startswith(('http:', 'dns:')) else 'Health check')
        pair = (level, label)
        counts[pair] = counts.get(pair, 0) + 1
    return '\n'.join(f'{level}: {label} ({count})' for (level, label), count in sorted(counts.items()))


def message_text(item):
    """Render fixed projections; never interpret free-text check messages."""
    if not valid_summary(item['summary']):
        raise ValueError('Invalid Telegram summary')
    stamp = datetime.datetime.fromtimestamp(item['created_at'], ZoneInfo('Europe/Warsaw'))
    title = '🧪 <b>Homelab monitor · Test</b>' if 'TEST delivery' in item['summary'] else '🏠 <b>Homelab monitor</b>'
    parts = [title, '🕒 <i>' + html.escape(stamp.strftime('%d %b %Y · %H:%M %Z')) + '</i>']
    rows = [re.fullmatch(r'(CRITICAL|WARNING|RECOVERED): (.+) \(([0-9]+)\)', line).groups()
            for line in item['summary'].splitlines()]
    for level, icon, label in SEVERITIES:
        entries = [(category, int(count)) for severity, category, count in rows if severity == level]
        if not entries:
            continue
        total = sum(count for _, count in entries)
        heading = f'{icon} <b>{label} · {total} ' + ('check' if total == 1 else 'checks') + '</b>'
        lines = [CATEGORY_ICONS[category] + ' ' + html.escape(category)
                 + (f' × {count}' if count > 1 else '') for category, count in entries]
        parts.extend(['', heading, '<blockquote>' + '\n'.join(lines) + '</blockquote>'])
    if 'details' in item:
        if not valid_details(item['details']):
            raise ValueError('Invalid Telegram alert details')
        parts.extend(['', '<b>Checks and next steps</b>'])
        for row in item['details']:
            text = CHECK_LABELS[row['key']] + ': ' + REASONS[row['reason']]
            if row['level'] != 'RECOVERED':
                text += '. ' + next_step(row['key'])
            parts.append(html.escape(text))
        if sum(int(count) for _, _, count in rows) > len(item['details']):
            parts.append('<i>Additional checks are listed in the local journal.</i>')
    parts.extend(['', '📋 <i>Details in the local journal.</i>',
                  '<tg-spoiler>Reference: ' + html.escape(item['id']) + '</tg-spoiler>'])
    text = '\n'.join(parts)
    if len(text.encode('utf-16-le')) // 2 > 4096:
        raise ValueError('Telegram message is too large')
    return text


def load_state(path, config):
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return {'version': 1, 'bot_id': config['bot_id'], 'chat_id': config['chat_id'],
                'checks': {}, 'pending': []}
    if (not isinstance(state, dict) or type(state.get('version')) is not int or state['version'] != 1
            or state.get('bot_id') != config['bot_id'] or state.get('chat_id') != config['chat_id']
            or not isinstance(state.get('checks'), dict) or not isinstance(state.get('pending'), list)
            or len(state['pending']) > MAX_PENDING):
        raise ValueError('Invalid or mismatched Telegram state; review required')
    for check in state['checks'].values():
        if (not isinstance(check, dict) or check.get('level') not in ('ok', 'warning', 'critical')
                or type(check.get('last_notified')) not in (int, float)
                or not math.isfinite(check['last_notified']) or check['last_notified'] < 0):
            raise ValueError('Invalid Telegram check state')
    for item in state['pending']:
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                or not re.fullmatch(r'[0-9a-f]{32}', item['id'])
                or item.get('status') not in STATUSES
                or type(item.get('attempts')) is not int or not 0 <= item['attempts'] <= MAX_ATTEMPTS
                or type(item.get('retry_at')) not in (int, float)
                or not math.isfinite(item['retry_at']) or item['retry_at'] < 0
                or type(item.get('created_at')) not in (int, float)
                or not 0 <= item['created_at'] <= 253402300799
                or not isinstance(item.get('summary'), str) or not valid_summary(item['summary'])
                or ('details' in item and not valid_details(item['details']))):
            raise ValueError('Invalid Telegram delivery state')
        if item['status'] == 'sending':
            item['status'] = 'uncertain'
    return state


def valid_summary(value):
    # Loaded queue content must satisfy the same output boundary as new content.
    labels = '|'.join(re.escape(label) for label in (*LABELS.values(), 'Containers', 'Service endpoints', 'Health check'))
    return 0 < len(value) <= 2000 and all(
        re.fullmatch(rf'(CRITICAL|WARNING|RECOVERED): ({labels}) \([1-9][0-9]*\)', line)
        for line in value.splitlines())


def enqueue(state, messages, checks, now):
    if messages:
        if len(state['pending']) >= MAX_PENDING:
            raise QueueFull('Telegram queue full; inspect the local journal')
        projected = summary(messages)
        if not valid_summary(projected):
            raise ValueError('Invalid Telegram summary')
        item = {'id': uuid.uuid4().hex, 'summary': projected, 'created_at': now,
                'status': 'queued', 'attempts': 0, 'retry_at': 0}
        details = project_details(messages, checks)
        if details:
            item['details'] = details
        # Reject oversized projections before advancing reminder history.
        message_text(item)
        state['pending'].append(item)
    # Retain only level/timing per source key; free-text messages are unnecessary.
    state['checks'] = {key: {'level': check['level'], 'last_notified': check['last_notified']}
                       for key, check in checks.items()}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send(token, chat_id, text):
    """Return confirmed/rejected/uncertain evidence, never raw provider errors."""
    request = urllib.request.Request('https://api.telegram.org/bot' + token + '/sendMessage',
        data=json.dumps({'chat_id': chat_id, 'text': text, 'parse_mode': 'HTML',
                         'link_preview_options': {'is_disabled': True}, 'protect_content': True}).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    http_status = 200
    try:
        try:
            response = urllib.request.build_opener(NoRedirect()).open(request, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
            http_status = error.code
        with response:
            raw = response.read(65537)
        if len(raw) > 65536:
            return 'uncertain', 0
        body = json.loads(raw)
        if not isinstance(body, dict):
            return 'uncertain', 0
        if http_status == 200 and body.get('ok') is True:
            result = body.get('result', {})
            chat = result.get('chat', {})
            if (type(result.get('message_id')) is int and result['message_id'] > 0
                    and type(chat.get('id')) is int and str(chat['id']) == chat_id
                    and chat.get('type') == 'private'):
                return 'confirmed', 0
        if body.get('ok') is False and type(body.get('error_code')) is int:
            code = body['error_code']
            if code == 429 and http_status in (200, 429):
                delay = body.get('parameters', {}).get('retry_after')
                if type(delay) is int and 1 <= delay <= 604800:
                    return 'rate_limited', delay
            if 400 <= code < 500 and code not in (408, 429):
                return 'blocked', 0
    except Exception:
        # The URL contains the token. Neither exception nor response is logged.
        pass
    return 'uncertain', 0


def deliver(state, path, token, now, save):
    # One request per scheduled run. Held items do not block later health changes.
    item = next((item for item in state['pending'] if item['status'] == 'queued'), None)
    if item is None or item['retry_at'] > now:
        return
    if item['attempts'] >= MAX_ATTEMPTS:
        item['status'] = 'blocked'
        save(path, state)
        return
    item['status'] = 'sending'
    item['attempts'] += 1
    save(path, state)  # If this fails, dispatch is forbidden.
    outcome, delay = send(token, state['chat_id'], message_text(item))
    if outcome == 'confirmed':
        state['pending'].remove(item)
    elif outcome == 'rate_limited' and item['attempts'] < MAX_ATTEMPTS:
        item['status'] = 'queued'
        item['retry_at'] = now + max(delay, 30 * 2 ** item['attempts']) + random.uniform(0, 30)
    else:
        item['status'] = 'blocked' if outcome in ('blocked', 'rate_limited') else 'uncertain'
    save(path, state)
