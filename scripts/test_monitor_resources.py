"""Resource checks use fixtures; never unmount, fill disks or allocate host RAM."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import monitor
import monitor_telegram as telegram


class FilesystemChecks(unittest.TestCase):
    def config(self, **extra):
        return {'path': '/', 'required_mount': '/', 'warning_percent': 85,
                'critical_percent': 95, 'minimum_free_gib': 2,
                'inode_warning_percent': 85, 'inode_critical_percent': 95, **extra}

    def usage(self, used=20, free=80, inodes=20, total_inodes=100):
        return SimpleNamespace(f_blocks=100, f_bfree=100-used, f_bavail=free,
                               f_frsize=1024**3, f_files=total_inodes,
                               f_favail=total_inodes-inodes)

    def result(self, usage, config=None):
        with patch.object(monitor, 'mounted_at', return_value=True), patch.object(
                monitor.os, 'statvfs', return_value=usage):
            return monitor.filesystem_status(config or self.config())

    def test_bytes_free_bytes_and_inode_thresholds(self):
        for used, free, inodes, level, reason in (
                (20, 80, 20, 'ok', 'disk_capacity'),
                (85, 15, 20, 'warning', 'disk_capacity'),
                (95, 5, 20, 'critical', 'disk_capacity'),
                (20, 1, 20, 'critical', 'disk_capacity'),
                (20, 80, 85, 'warning', 'inode_capacity'),
                (20, 80, 95, 'critical', 'inode_capacity'),
                (85, 15, 95, 'critical', 'inode_capacity'),
                (95, 5, 85, 'critical', 'disk_capacity')):
            with self.subTest(used=used, free=free, inodes=inodes):
                result = self.result(self.usage(used, free, inodes))
                self.assertEqual((result['level'], result['reason']), (level, reason))

    def test_missing_mount_never_reads_parent_capacity(self):
        with patch.object(monitor, 'mounted_at', return_value=False), patch.object(
                monitor.os, 'statvfs') as statvfs:
            result = monitor.filesystem_status(self.config())
        self.assertEqual((result['level'], result['reason']), ('critical', 'mount_missing'))
        statvfs.assert_not_called()

    def test_mount_id_of_open_directory_must_match_exact_mountpoint(self):
        # Same device number for root and a bind mount: IDs, not st_dev, matter.
        info = '10 1 8:1 / / rw - ext4 /dev/fixture rw\n11 10 8:1 /data /backup\\040disk rw - ext4 /dev/fixture rw\n'
        for identifier, mount, expected in [('11', '/backup disk', True),
                                             ('10', '/backup disk', False),
                                             ('12', '/', False)]:
            with self.subTest(identifier=identifier), patch.object(Path, 'read_text',
                    side_effect=['pos:\t0\nmnt_id:\t' + identifier + '\n', info]):
                self.assertEqual(monitor.mounted_at(123, mount), expected)

    def test_capacity_is_read_from_same_open_directory_and_descriptor_closes(self):
        with (patch.object(monitor.os, 'open', return_value=123), patch.object(
                monitor.os, 'close') as close, patch.object(monitor, 'mounted_at', return_value=True) as mounted,
                patch.object(monitor.os, 'statvfs', return_value=self.usage()) as statvfs):
            monitor.filesystem_status(self.config())
        mounted.assert_called_once_with(123, '/')
        statvfs.assert_called_once_with(123)
        close.assert_called_once_with(123)

    def test_unknown_inode_capacity_is_failure_only_when_configured(self):
        with self.assertRaises(ValueError):
            self.result(self.usage(inodes=0, total_inodes=0))
        config = self.config()
        del config['inode_warning_percent'], config['inode_critical_percent']
        self.assertEqual(self.result(self.usage(inodes=0, total_inodes=0), config)['level'], 'ok')

    def test_descriptor_closes_when_mount_observation_fails(self):
        with patch.object(monitor.os, 'open', return_value=123), patch.object(
                monitor.os, 'close') as close, patch.object(monitor, 'mounted_at', side_effect=OSError):
            with self.assertRaises(OSError):
                monitor.filesystem_status(self.config())
        close.assert_called_once_with(123)


class MemoryChecks(unittest.TestCase):
    def test_available_ram_includes_reclaimable_memory_and_boundary_severities(self):
        config = {'warning_available_percent': 10, 'critical_available_percent': 5}
        for available, expected in [(80, 'ok'), (10, 'warning'), (5, 'critical'), (0, 'critical')]:
            with self.subTest(available=available), patch.object(Path, 'read_text', return_value=(
                    f'MemTotal: 100 kB\nMemFree: 0 kB\nMemAvailable: {available} kB\n')):
                self.assertEqual(monitor.memory_status(config)['level'], expected)

    def test_unavailable_or_invalid_observations_do_not_report_healthy(self):
        config = {'warning_available_percent': 10, 'critical_available_percent': 5}
        for text in ('MemTotal: 0 kB\nMemAvailable: 0 kB', 'MemTotal: 100 kB',
                     'MemTotal: 100 kB\nMemAvailable: -1 kB',
                     'MemTotal: 100 kB\nMemAvailable: 101 kB'):
            with self.subTest(text=text), patch.object(Path, 'read_text', return_value=text):
                with self.assertRaises((ValueError, KeyError)):
                    monitor.memory_status(config)


class ResourceIntegration(unittest.TestCase):
    def test_validation_rejects_bad_thresholds_and_ambiguous_mounts_before_io(self):
        disk = FilesystemChecks().config()
        for config in ({'disk': {**disk, 'warning_percent': True}},
                       {'disk': {**disk, 'critical_percent': float('nan')}},
                       {'disk': {**disk, 'minimum_free_gib': -1}},
                       {'disk': {**disk, 'inode_critical_percent': 80}},
                       {'disk': {**disk, 'path': '/backups', 'required_mount': '/backup'}},
                       {'disk': {**disk, 'path': '/backup/../', 'required_mount': '/backup'}},
                       {'disks': [disk]}, {'disks': [{**disk, 'id': 'backup'}] * 2},
                       {'memory': {'warning_available_percent': 5, 'critical_available_percent': 10}},
                       {'memory': None}):
            with self.subTest(config=config), patch.object(monitor.os, 'open') as opened:
                with self.assertRaises(ValueError):
                    monitor.collect(config, 1000)
                opened.assert_not_called()

    def test_each_filesystem_and_memory_failure_is_isolated_and_alerts_recover(self):
        disk = FilesystemChecks().config()
        config = {'disk': disk, 'disks': [{**disk, 'id': 'backup'}],
                  'memory': {'warning_available_percent': 10, 'critical_available_percent': 5},
                  'containers': [], 'http': [], 'backrest': {'container': 'missing'}}
        with patch.object(monitor, 'filesystem_status', side_effect=[
                {'level': 'ok', 'message': 'Root healthy'}, PermissionError('SECRET')]), patch.object(
                monitor, 'memory_status', return_value={'level': 'critical', 'reason': 'memory_low',
                                                        'message': 'Low RAM'}), patch.object(
                monitor, 'run', return_value=SimpleNamespace(stdout='', returncode=0)):
            results = monitor.collect(config, 1000)
        self.assertEqual(results['disk']['level'], 'ok')
        self.assertEqual(results['disk:backup']['level'], 'critical')
        self.assertEqual(results['memory']['level'], 'critical')
        self.assertNotIn('SECRET', json.dumps(results))
        messages, state = monitor.transitions({}, results, 1000, 600)
        details = telegram.project_details(messages, state)
        self.assertIn({'key': 'memory', 'level': 'CRITICAL', 'reason': 'memory_low'}, details)
        self.assertIn('Disk space', telegram.summary(messages))
        results['memory'] = {'level': 'ok', 'message': 'RAM recovered'}
        messages, _ = monitor.transitions(state, results, 1001, 600)
        self.assertEqual(len(messages), 1)
        self.assertIn('RECOVERED [memory]', messages[0])

    def test_resource_details_are_allowlisted_and_roundtrip_retained_queue(self):
        checks = {'disk': {'reason': 'inode_capacity', 'level': 'critical', 'last_notified': 1000},
                  'memory': {'reason': 'memory_low', 'level': 'warning', 'last_notified': 1000}}
        messages = ['CRITICAL [disk] PRIVATE-PATH', 'WARNING [memory] PRIVATE-PROCESS']
        details = telegram.project_details(messages, checks)
        item = {'id': 'fixture', 'summary': telegram.summary(messages), 'created_at': 1000, 'details': details}
        text = telegram.message_text(item)
        self.assertIn('inode capacity', text)
        self.assertIn('Host memory', text)
        self.assertNotIn('PRIVATE', text)
        settings = {'bot_id': '123', 'chat_id': '456'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'telegram.json'
            state = telegram.load_state(path, settings)
            telegram.enqueue(state, messages, checks, 1000)
            monitor.save_state(path, state)
            self.assertEqual(telegram.load_state(path, settings)['pending'][0]['details'], details)


if __name__ == '__main__':
    unittest.main()
