#!/usr/bin/env python3
"""Short-lived homelab health checks. Emits state changes and reminders to journald."""
import argparse
import datetime
import fcntl
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
from types import SimpleNamespace
import urllib.request

import monitor_telegram

ROOT = Path(__file__).resolve().parents[1]


def save_state(path, state):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w') as output:
        os.chmod(temporary, 0o600)
        json.dump(state, output, indent=2)
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def run(command, timeout=15):
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout)


def disk_status(config, usage):
    used = usage.used / usage.total * 100
    free = usage.free / 1024**3
    if used >= config['critical_percent'] or free < config['minimum_free_gib']:
        level = 'critical'
    elif used >= config['warning_percent']:
        level = 'warning'
    else:
        level = 'ok'
    return {'level': level, 'message': f"Disk {config['path']}: {used:.1f}% used, {free:.1f} GiB free"}


def mounted_at(descriptor, mount):
    # Match the opened directory's Linux mount ID, including bind mounts. Opening
    # first prevents an unmount between verification and statvfs from silently
    # measuring the parent filesystem. Keep this in the collector's namespace.
    fields = dict(line.split(':', 1) for line in Path(f'/proc/self/fdinfo/{descriptor}').read_text().splitlines())
    identifier = fields['mnt_id'].strip()
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        parts = line.split()
        if parts[0] == identifier:
            target = re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), parts[4])
            return target == str(Path(mount).resolve())
    return False


def filesystem_status(config):
    path = Path(config['path'])
    descriptor = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        if config.get('required_mount') and not mounted_at(descriptor, config['required_mount']):
            return {'level': 'critical', 'reason': 'mount_missing',
                    'message': 'Required filesystem mount is missing or does not contain the configured path'}
        # Both observations use the same opened filesystem, never a parent fallback.
        usage = os.statvfs(descriptor)
    finally:
        os.close(descriptor)
    total = usage.f_blocks * usage.f_frsize
    free = usage.f_bavail * usage.f_frsize
    used = (usage.f_blocks - usage.f_bfree) * usage.f_frsize
    result = disk_status(config, SimpleNamespace(total=total, used=used, free=free))
    result['reason'] = 'disk_capacity'
    if 'inode_warning_percent' in config:
        info = usage
        if info.f_files <= 0 or not 0 <= info.f_favail <= info.f_files:
            raise ValueError('Inode observation unavailable')
        used = (info.f_files - info.f_favail) / info.f_files * 100
        level = ('critical' if used >= config['inode_critical_percent'] else
                 'warning' if used >= config['inode_warning_percent'] else 'ok')
        if {'ok': 0, 'warning': 1, 'critical': 2}[level] > {'ok': 0, 'warning': 1, 'critical': 2}[result['level']]:
            result['level'], result['reason'] = level, 'inode_capacity'
        result['message'] += f', {used:.1f}% inodes used'
    return result


def memory_status(config, path=Path('/proc/meminfo')):
    values = {parts[0].rstrip(':'): int(parts[1])
              for line in path.read_text().splitlines() if len(parts := line.split()) >= 2}
    total, available = values['MemTotal'], values['MemAvailable']
    if total <= 0 or not 0 <= available <= total:
        raise ValueError('Invalid memory observation')
    percent = available / total * 100
    level = ('critical' if percent <= config['critical_available_percent'] else
             'warning' if percent <= config['warning_available_percent'] else 'ok')
    return {'level': level, 'reason': 'memory_low',
            'message': f'RAM: {available / 1048576:.1f} GiB available ({percent:.1f}%)'}


def smart_status(config):
    # Health only: -a also reads an unsupported self-test log on this NVMe.
    # The system unit runs as root; do not broaden sudo permissions here.
    process = run(['/usr/sbin/smartctl', '-H', config['device']])
    if process.returncode >= 0 and process.returncode & 8:
        return {'level': 'critical', 'reason': 'smart_failed',
                'message': 'SMART reports failing drive health'}
    passed = re.search(r'^SMART overall-health self-assessment test result: PASSED\s*$',
                       process.stdout, re.MULTILINE)
    if process.returncode or not passed:
        return {'level': 'critical', 'reason': 'check_failed',
                'message': 'SMART health observation could not complete'}
    return {'level': 'ok', 'reason': 'smart_ok', 'message': 'SMART drive health passed'}


def validate_resource_config(config):
    def number(value):
        return type(value) in (int, float) and math.isfinite(value)

    disks = config.get('disks', [])
    if not isinstance(disks, list) or len(disks) > 4:
        raise ValueError('Invalid additional filesystem list')
    ids = set()
    for disk in ([config['disk']] if 'disk' in config else []) + disks:
        if not isinstance(disk, dict):
            raise ValueError('Invalid filesystem configuration')
        path = disk.get('path')
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise ValueError('Filesystem path must be absolute')
        warning, critical = disk.get('warning_percent'), disk.get('critical_percent')
        minimum = disk.get('minimum_free_gib')
        if (not number(warning) or not number(critical) or not 0 < warning < critical <= 100
                or not number(minimum) or minimum < 0):
            raise ValueError('Invalid filesystem capacity thresholds')
        if 'required_mount' in disk:
            mount = disk['required_mount']
            if (not isinstance(mount, str) or not Path(mount).is_absolute()
                    or '..' in Path(path).parts or '..' in Path(mount).parts
                    or not Path(path).is_relative_to(Path(mount))):
                raise ValueError('Invalid required filesystem mount')
        if 'inode_warning_percent' in disk or 'inode_critical_percent' in disk:
            warning, critical = disk.get('inode_warning_percent'), disk.get('inode_critical_percent')
            if not number(warning) or not number(critical) or not 0 < warning < critical <= 100:
                raise ValueError('Invalid inode thresholds')
    for disk in disks:
        identifier = disk.get('id')
        if (not isinstance(identifier, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,39}', identifier)
                or identifier in ids or 'required_mount' not in disk):
            raise ValueError('Additional filesystems require unique IDs and explicit mounts')
        ids.add(identifier)
    if 'memory' in config:
        memory = config['memory']
        if not isinstance(memory, dict):
            raise ValueError('Invalid memory configuration')
        warning, critical = memory.get('warning_available_percent'), memory.get('critical_available_percent')
        if not number(warning) or not number(critical) or not 0 <= critical < warning <= 100:
            raise ValueError('Invalid memory thresholds')
    if 'smart' in config:
        smart = config['smart']
        if (not isinstance(smart, dict) or not isinstance(smart.get('device'), str)
                or not re.fullmatch(r'/dev/nvme[0-9]+n[0-9]+', smart['device'])):
            raise ValueError('SMART requires an absolute NVMe namespace device')


def backup_status(operations, config, now):
    backups = [op for op in operations if 'operationBackup' in op
               and not op['operationBackup'].get('dryRun', False)]
    finished = [op for op in backups if op.get('status') not in
                ('STATUS_PENDING', 'STATUS_INPROGRESS')]
    successes = [op for op in backups if op.get('status') == 'STATUS_SUCCESS']
    if not successes:
        return {'level': 'critical', 'message': 'No successful backup run found in Backrest history'}
    newest_success = max(successes, key=lambda op: int(op.get('unixTimeEndMs', 0)))
    age = now - int(newest_success.get('unixTimeEndMs', 0)) / 1000
    if age < -300:
        return {'level': 'critical', 'message': 'Latest backup timestamp is in the future; check server clock'}
    if age > config['maximum_age_hours'] * 3600:
        return {'level': 'critical', 'message': f'Latest successful backup is {age / 3600:.1f} hours old'}
    latest = max(finished, key=lambda op: int(op.get('unixTimeStartMs', 0)))
    status = latest.get('status')
    if status == 'STATUS_WARNING':
        return {'level': 'warning', 'message': 'Latest backup completed with warnings; inspect Backrest'}
    if status != 'STATUS_SUCCESS':
        return {'level': 'critical', 'message': f'Latest backup did not succeed ({status}); inspect Backrest'}
    return {'level': 'ok', 'message': f'Latest successful backup is {max(age, 0) / 3600:.1f} hours old'}


def recovery_status(config, now):
    path = Path(config['status_file'])
    if not path.is_file():
        return {'level': 'critical', 'message': 'No scheduled recovery verification result exists'}
    status = json.loads(path.read_text())
    last_success = status.get('last_success_at')
    started = status.get('started_at')
    if not isinstance(started, (int, float)) or started > now + 300:
        return {'level': 'critical', 'message': 'Recovery verification timestamp is invalid'}
    if status.get('status') == 'running':
        if now - started > config['maximum_running_minutes'] * 60:
            return {'level': 'critical', 'message': 'Recovery verification is stuck or was interrupted'}
        if last_success is None:
            return {'level': 'ok', 'message': 'Initial recovery verification is running'}
    elif status.get('status') != 'success':
        return {'level': 'critical', 'message': 'Latest recovery verification failed; inspect its private log'}
    if not isinstance(last_success, (int, float)) or last_success > now + 300:
        return {'level': 'critical', 'message': 'Recovery verification success timestamp is invalid'}
    age = max(0, now - last_success) / 3600
    level = 'critical' if age > config['maximum_age_hours'] else 'ok'
    return {'level': level, 'message': f'Last successful recovery verification is {age:.1f} hours old'}


def container_status(name, state, now, grace_seconds=0):
    health = state.get('Health', {}).get('Status')
    if state.get('Status') != 'running':
        level, reason = 'critical', 'container_stopped'
        message = state.get('Status', 'missing or Docker unavailable')
    elif health == 'starting':
        try:
            started = datetime.datetime.fromisoformat(state['StartedAt'].replace('Z', '+00:00'))
            age = now - started.timestamp() if started.tzinfo else -1
        except (KeyError, ValueError, TypeError, AttributeError):
            age = -1
        if 0 <= age < grace_seconds:
            return {'level': 'warning', 'reason': 'container_starting', 'startup_grace': True,
                    'message': f'Container {name}: health starting (startup grace, {age:.0f}/{grace_seconds}s)'}
        else:
            level, reason, message = 'critical', 'container_starting', 'health starting beyond grace or invalid start time'
    elif health == 'unhealthy':
        level, reason, message = 'critical', 'container_unhealthy', 'health unhealthy'
    else:
        level, reason = 'ok', 'container_running'
        message = 'running' + (f', {health}' if health else ', no application healthcheck')
    return {'level': level, 'reason': reason, 'message': f'Container {name}: {message}'}


def validate_probe_config(config):
    grace = config.get('container_start_grace_seconds', 0)
    if type(grace) is not int or not 0 <= grace <= 600:
        raise ValueError('Invalid container startup grace')
    targets = config.get('dns', [])
    if not isinstance(targets, list) or len(targets) > 4:
        raise ValueError('Invalid DNS probe list')
    ids = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError('Invalid DNS probe')
        identifier = target.get('id')
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,39}', identifier) or identifier in ids:
            raise ValueError('Invalid or duplicate DNS probe ID')
        ids.add(identifier)
        if not isinstance(target.get('server'), str):
            raise ValueError('Invalid DNS server')
        ipaddress.ip_address(target['server'])
        if type(target.get('port')) is not int or not 1 <= target['port'] <= 65535:
            raise ValueError('Invalid DNS port')
        name = target.get('name')
        if (not isinstance(name, str) or len(name) > 253
                or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                           for label in name.rstrip('.').split('.'))):
            raise ValueError('Invalid DNS name')
        addresses = target.get('expected_addresses')
        if addresses is not None:
            if not isinstance(addresses, list) or not 1 <= len(addresses) <= 8:
                raise ValueError('Invalid expected DNS addresses')
            for address in addresses:
                if not isinstance(address, str):
                    raise ValueError('Invalid expected DNS address')
                ipaddress.IPv4Address(address)
    http_targets = config.get('http', [])
    if not isinstance(http_targets, list) or len(http_targets) > 4:
        raise ValueError('Invalid HTTP probe list')
    for target in http_targets:
        if not isinstance(target, dict):
            raise ValueError('Invalid HTTP probe')
        code = target.get('expected_status', 200)
        if type(code) is not int or not 200 <= code <= 299:
            raise ValueError('HTTP probes require an expected successful status')


def http_status(target):
    command = ['curl', '--disable', '--silent', '--show-error', '--fail', '--max-time', '5',
               '--write-out', '\n%{http_code}']
    if 'expected' not in target:
        command += ['--output', os.devnull]
    if target.get('resolve'):
        command += ['--resolve', target['resolve']]
    if target.get('ca_file'):
        command += ['--cacert', str(ROOT / target['ca_file'])]
    process = run(command + [target['url']], timeout=7)
    body, _, code = process.stdout.rpartition('\n')
    failed = (process.returncode or code != str(target.get('expected_status', 200))
              or ('expected' in target and body.strip() != target['expected']))
    return {'level': 'critical' if failed else 'ok', 'reason': 'http_failed' if failed else 'http_ok',
            'message': f"{target['id']} health endpoint " + ('failed' if failed else 'responded')}


def dns_status(target):
    # Explicit server, no user digrc/search suffixes, one bounded read-only A query.
    process = run(['dig', '-r', '@' + target['server'], '-p', str(target['port']),
                   target['name'].rstrip('.') + '.', 'A', '+time=2', '+tries=1',
                   '+noall', '+comments', '+answer', '+nosearch', '+notcp', '+ignore'], timeout=4)
    if (process.returncode or not re.search(r'\bstatus: NOERROR\b', process.stdout)
            or re.search(r';; flags:[^;]*\btc\b', process.stdout)):
        return {'level': 'critical', 'reason': 'dns_failed', 'message': f"{target['id']} DNS query failed"}
    answers = set()
    for line in process.stdout.splitlines():
        fields = line.split()
        if len(fields) == 5 and fields[2:4] == ['IN', 'A']:
            try:
                answers.add(str(ipaddress.IPv4Address(fields[4])))
            except ipaddress.AddressValueError:
                pass
    expected = target.get('expected_addresses')
    healthy = bool(answers) and (expected is None or answers.issubset(set(expected)))
    return {'level': 'ok' if healthy else 'critical', 'reason': 'dns_ok' if healthy else 'dns_answer',
            'message': f"{target['id']} DNS " + ('answer verified' if healthy else 'answer missing or unexpected')}


def collect(config, now):
    validate_probe_config(config)
    validate_resource_config(config)
    results = {}
    def check(key, function):
        try:
            results[key] = function()
        except Exception as error:
            # Exception strings and response bodies can contain credentials or URLs.
            results[key] = {'level': 'critical', 'reason': 'check_failed',
                            'message': f'Check could not complete ({type(error).__name__})'}
    check('disk', lambda: filesystem_status(config['disk']))
    for disk in config.get('disks', []):
        check('disk:' + disk['id'], lambda disk=disk: filesystem_status(disk))
    if 'memory' in config:
        check('memory', lambda: memory_status(config['memory']))
    if 'smart' in config:
        check('smart', lambda: smart_status(config['smart']))
    containers = {}
    try:
        template = '{"name":{{json .Name}},"state":{{json .State}},"networks":{{json .NetworkSettings.Networks}}}'
        process = run(['docker', 'inspect', '--format', template, *config['containers']])
        for line in process.stdout.splitlines():
            item = json.loads(line)
            containers[item['name'].lstrip('/')] = item
        if process.returncode and not containers:
            raise RuntimeError('Docker unavailable')
    except Exception as error:
        results['docker'] = {'level': 'critical', 'message': f'Docker inspection failed ({type(error).__name__})'}
    for name in config['containers']:
        item = containers.get(name)
        state = item.get('state', {}) if item else {}
        results['container:' + name] = container_status(name, state, now, config.get('container_start_grace_seconds', 0))
    for target in config['http']:
        check('http:' + target['id'], lambda target=target: http_status(target))
    for target in config.get('dns', []):
        check('dns:' + target['id'], lambda target=target: dns_status(target))
    def backrest_check():
        backup = config['backrest']
        ip = containers[backup['container']]['networks'][backup['network']]['IPAddress']
        request = urllib.request.Request(
            f'http://{ip}:9898/v1.Backrest/GetOperations',
            data=json.dumps({'selector': {'planId': backup['plan']}}).encode(),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.load(response)
        return backup_status(body['operations'], backup, now)
    check('backup', backrest_check)
    if config.get('recovery_test'):
        check('backup:recovery', lambda: recovery_status(config['recovery_test'], now))
    return results


def transitions(previous, results, now, reminder_seconds):
    messages = []
    state = {}
    for key, result in results.items():
        old = previous.get(key, {})
        if result.get('startup_grace') is True:
            # Readiness is still unknown. Neither declare recovery nor erase a
            # previous incident/reminder clock while the container is starting.
            state[key] = old or {'level': 'ok', 'last_notified': 0}
            continue
        changed = old.get('level', 'ok') != result['level']
        reminder = result['level'] != 'ok' and now - old.get('last_notified', 0) >= reminder_seconds
        notified = old.get('last_notified', 0)
        if changed or reminder:
            kind = 'RECOVERED' if result['level'] == 'ok' else result['level'].upper()
            messages.append(f'{kind} [{key}] {result["message"]}')
            notified = now
        state[key] = {**result, 'last_notified': notified}
    return messages, state


def telegram_notifications(config, results, state_dir, now):
    notification = monitor_telegram.resolve_config(
        config['notification'].get('telegram', {'enabled': False}), ROOT)
    if not notification['enabled']:
        return 0
    path = state_dir / 'telegram.json'
    state = monitor_telegram.load_state(path, notification)
    messages, checks = transitions(state['checks'], results, now, config['reminder_hours'] * 3600)
    queue_full = False
    try:
        monitor_telegram.enqueue(state, messages, checks, now)
    except monitor_telegram.QueueFull:
        # Drain eligible old work while preserving unadvanced reminder history.
        queue_full = True
    save_state(path, state)
    token = monitor_telegram.load_credentials(ROOT / notification['credentials_file'], notification['bot_id'])
    monitor_telegram.deliver(state, path, token, now, save_state)
    held = sum(item['status'] in ('uncertain', 'blocked') for item in state['pending'])
    print(f'Telegram delivery: {len(state["pending"])} pending; {held} require review; queue_full={queue_full}', flush=True)
    return int(queue_full or bool(state['pending']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Show current checks without changing saved alert state')
    parser.add_argument('--config', type=Path, default=ROOT / 'monitoring/config.json')
    parser.add_argument('--state-dir', type=Path, default=Path('/var/lib/homelab-monitor'))
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    notification = config['notification']
    if notification['type'] != 'journal':
        raise RuntimeError('Notification delivery is not configured for that type')
    if args.check:
        results = collect(config, time.time())
        print(json.dumps(results, indent=2))
        return int(any(r['level'] != 'ok' for r in results.values()))
    args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    # systemd serializes its unit; this also excludes overlapping manual invocations.
    with (args.state_dir / 'monitor.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return run_monitor(config, args.state_dir)


def run_monitor(config, state_dir):
    now = time.time()
    results = collect(config, now)
    state_file = state_dir / 'state.json'
    try:
        saved = json.loads(state_file.read_text())
    except FileNotFoundError:
        saved = {}
    messages, checks = transitions(saved.get('checks', {}), results, now, config['reminder_hours'] * 3600)
    for message in messages:
        print(message, flush=True)
    unhealthy = sum(r['level'] != 'ok' for r in results.values())
    print(f'CHECK {len(results)} checks; {unhealthy} problems; {len(messages)} alert changes/reminders', flush=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    state = {'checked_at': stamp, 'checks': checks, 'pending': saved.get('pending', [])}
    # Preserve the old pending queue for archival; never send it through Telegram.
    save_state(state_file, state)
    failed = 0
    try:
        failed = telegram_notifications(config, results, state_dir, now)
    except Exception as error:
        print(f'Telegram delivery failed ({type(error).__name__}); retained state requires review', flush=True)
        failed = 1
    # Unhealthy services are reported in alerts; nonzero service exit is reserved
    # for checker/delivery failures, so systemd can distinguish those cases.
    return failed


if __name__ == '__main__':
    raise SystemExit(main())
