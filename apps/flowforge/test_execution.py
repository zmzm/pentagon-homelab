"""Production execution tests: disposable queue/workspace, no model or real task."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from contextlib import redirect_stderr

RUNNER = Path(__file__).resolve().parents[3] / 'flow-forge'
sys.path.insert(0, str(RUNNER))
spec = importlib.util.spec_from_file_location('execution_api', Path(__file__).with_name('execution.py'))
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

from flowforge_config import RuntimeContext
from flowforge_execution import Execution
from flowforge_models import RunResult
from flowforge_storage import atomic_json, read_tasks_jsonl, write_tasks_jsonl
import pipeline_runner as pr

POPEN = subprocess.Popen

# Disposable Python workers only: no FlowForge engine, providers, or real tasks.
WORKER = '''
import json, os, pathlib, signal, sys, time
path, status, mode = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
if mode == 'ignore':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
elif mode == 'graceful':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
path.with_suffix('.ready').touch()
if mode != 'immediate':
    while not path.with_suffix('.release').exists():
        time.sleep(0.01)
if status != 'RUNNING':
    record = json.loads(path.read_text())
    record.update(status=status, error='fixture-error' if status == 'FAILED' else None,
                  finished_at=123, completed=1 if status == 'DONE' else 0)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(record))
    os.replace(temporary, path)
'''


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        self.task = self.project / 'task.md'
        self.task.write_text('# Execution fixture\nImplement only this disposable task.\n')
        self.queue = self.root / 'tasks.jsonl'
        write_tasks_jsonl(self.queue, [{'id': 'test', 'task_file': str(self.task), 'status': 'todo'}])
        self.library = self.root / 'library'
        (self.library / 'agents').mkdir(parents=True)
        for name in ('concept-plan', 'grounded-hard', 'execution-plan'):
            (self.library / 'agents' / (name+'.md')).write_text('---\ndescription: Fixture\nmode: primary\n---\nFixture only\n')
        self.workflow = self.root / 'steps.json'
        atomic_json(self.workflow, {'steps': [
            {'id': step, 'label': step, 'agent': agent, 'model': 'fixture/model'}
            for step, agent in zip(('concept', 'grounded', 'execution'),
                                   ('concept-plan', 'grounded-hard', 'execution-plan'))]})
        self.context = RuntimeContext('mentory', self.project, self.queue, self.root/'runs',
                                      self.root, agents_dir=self.library,
                                      workflow_file=self.workflow, opencode=sys.executable)
        self.resolver = patch.object(api, 'resolve_context', return_value=self.context)
        self.resolver.start()
        self.addCleanup(self.resolver.stop)
        self.payload = {'workflow': 'task-execution', 'input': {
            'project': 'mentory', 'task_id': 'test',
            'task_sha256': hashlib.sha256(self.task.read_bytes()).hexdigest()}}
        self.record = {'schema_version': 1, 'run_id': 'execution-12345678-1234-1234-1234-123456789abc',
                       'workflow': 'task-execution', **self.payload['input'], 'status': 'RUNNING',
                       'outputs': {}, 'completed': 0, 'failed': 0}
        self.path = self.root / (self.record['run_id']+'.json')
        atomic_json(self.path, self.record)

    def test_real_engine_runs_all_three_steps_and_persists_queue_and_history(self):
        calls = []
        names = {'concept-plan': 'concept-plan.md', 'grounded-hard': 'grounded-plan.md',
                 'execution-plan': 'execution.md'}
        def process(**kwargs):
            self.assertIsNone(Execution.open(self.context), 'Workspace/queue locks must be held')
            calls.append(kwargs['agent'])
            report = 'Verified fixture output'
            # The installed runner may require an attempt-bound execution report.
            if kwargs['agent'] == 'execution-plan':
                metadata = re.search(r'<!-- flowforge-completion: (\{.*\}) -->', kwargs['message'])
                if metadata:
                    report = metadata.group(0) + '\n' + report
            (kwargs['files'][0].parent / names[kwargs['agent']]).write_text(report)
            return 0, '', 'fixture-session', False
        with patch.object(pr, 'run_opencode_step_stream', side_effect=process):
            api.run_record(self.path)
        result = json.loads(self.path.read_text())
        self.assertEqual(result['status'], 'DONE')
        self.assertEqual(calls, list(names))
        row = read_tasks_jsonl(self.queue)[0]
        self.assertEqual(row['status'], 'done')
        self.assertEqual(set(row['outputs']), {'concept', 'grounded', 'execution'})
        self.assertTrue(row['history'][-1]['ok'])

    def test_changed_input_is_rejected_before_any_queue_update(self):
        before = self.queue.read_bytes()
        self.task.write_text('Changed after approval')
        with patch.object(pr, 'run_selected_task') as run:
            api.run_record(self.path)
        run.assert_not_called()
        self.assertEqual(self.queue.read_bytes(), before)
        self.assertEqual(json.loads(self.path.read_text())['error'], 'TASK_CHANGED_REVIEW_AGAIN')

    def test_fresh_session_requires_actual_boolean_and_failed_exact_task(self):
        for invalid in (None, 0, 1, 'true', 'false', [], {}):
            with self.subTest(value=invalid), self.assertRaises(api.Failure):
                api.validate_request({'workflow': 'task-execution',
                    'input': {**self.payload['input'], 'fresh_session': invalid}})
        for value in (False, True):
            data = {**self.payload['input'], 'fresh_session': value}
            self.assertEqual(api.validate_request({'workflow': 'task-execution', 'input': data}), data)
        service = self.service()
        with patch.object(api.subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(api.Failure, 'FRESH_SESSION_REQUIRES_FAILED_TASK'):
                service.submit({'workflow': 'task-execution',
                    'input': {**self.payload['input'], 'fresh_session': True}})
        spawn.assert_not_called()
        self.record['fresh_session'] = True
        atomic_json(self.path, self.record)
        with patch.object(Execution, 'run_task') as run:
            self.assertEqual(api.worker_main(self.path), api.EXIT_FAILED)
        run.assert_not_called()
        self.assertEqual(read_tasks_jsonl(self.queue)[0]['status'], 'todo')

    def test_unsupported_engine_rejects_fresh_session_before_spawn(self):
        write_tasks_jsonl(self.queue, [{'id': 'test', 'task_file': str(self.task), 'status': 'failed'}])
        service = self.service()
        with patch.object(api, 'supports_fresh_session', return_value=False), \
                patch.object(api.subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(api.Failure, 'FRESH_SESSION_UNSUPPORTED'):
                service.submit({'workflow': 'task-execution',
                    'input': {**self.payload['input'], 'fresh_session': True}})
        spawn.assert_not_called()
        self.assertEqual(list(service.state.glob('execution-*.json')), [])

    def test_fresh_engine_resume_keeps_checkpoints_and_workspace_edits(self):
        calls = []
        fail_execution = True
        names = {'concept-plan': 'concept-plan.md', 'grounded-hard': 'grounded-plan.md',
                 'execution-plan': 'execution.md'}
        edit = self.project / 'preserved.txt'
        def process(**kwargs):
            calls.append((kwargs['agent'], kwargs.get('session_id')))
            if kwargs['agent'] == 'execution-plan' and fail_execution:
                edit.write_text('Keep this work')
                return 1, '', 'ses_old', False
            report = 'Fixture'
            if kwargs['agent'] == 'execution-plan':
                report = re.search(r'<!-- flowforge-completion: (\{.*\}) -->', kwargs['message']).group(0)
            (kwargs['files'][0].parent / names[kwargs['agent']]).write_text(report)
            return 0, '', 'ses_new', False
        with patch.object(pr, 'run_opencode_step_stream', side_effect=process):
            self.assertEqual(api.worker_main(self.path), api.EXIT_FAILED)
            checkpoints = read_tasks_jsonl(self.queue)[0]['checkpoints']
            self.assertEqual(set(checkpoints), {'concept', 'grounded'})
            fail_execution = False
            calls.clear()
            atomic_json(self.path, {**self.record, 'fresh_session': True})
            self.assertEqual(api.worker_main(self.path), api.EXIT_OK)
        self.assertEqual(calls, [('execution-plan', None)])
        self.assertEqual(edit.read_text(), 'Keep this work')
        row = read_tasks_jsonl(self.queue)[0]
        self.assertEqual(row['status'], 'done')
        for step, checkpoint in checkpoints.items():
            self.assertEqual(row['checkpoints'][step], checkpoint)
        self.assertEqual(json.loads(self.path.read_text())['fresh_session'], True)

    def test_structured_failure_and_recoverable_errors_are_separate(self):
        from flowforge_opencode import PERMISSION_REJECTION
        secret = 'secret-token-and-tool-input'
        def run(task_id, callback, control, **options):
            callback({'kind': 'run_start', 'attempt_id': 'fixture-attempt'})
            callback({'kind': 'session', 'session_id': 'ses_fixture'})
            for index in range(8):
                callback({'kind': 'opencode_event', 'event': {'type': 'tool_use', 'part': {
                    'tool': 'bash', 'state': {'status': 'error',
                        'error': PERMISSION_REJECTION if index == 7 else secret, 'input': secret}}}})
            callback({'kind': 'error', 'text': secret})
            return RunResult(ok, task_id, 'ses_fixture', None, secret,
                             None if ok else 'execution', 'fixture-attempt')
        for ok in (False, True):
            with self.subTest(ok=ok):
                atomic_json(self.path, self.record)
                with patch.object(Execution, 'run_task', side_effect=run), \
                        self.assertLogs(level='WARNING') as logs:
                    code = api.worker_main(self.path)
                result = json.loads(self.path.read_text())
                self.assertEqual(code, api.EXIT_OK if ok else api.EXIT_FAILED)
                self.assertEqual(result['status'], 'DONE' if ok else 'FAILED')
                detail = result['diagnostics']
                self.assertEqual(detail['attempt_id'], 'fixture-attempt')
                self.assertEqual(detail['session_id'], 'ses_fixture')
                self.assertEqual(detail['recent_tool_failure_categories'], ['tool_error'] * 4 + ['permission_denied'])
                if ok:
                    self.assertNotIn('terminal_category', detail)
                    self.assertNotIn('failed_stage', detail)
                else:
                    self.assertEqual(result['error'], 'EXECUTION_PIPELINE_FAILED')
                    self.assertEqual(detail['failed_stage'], 'execution')
                    self.assertEqual(detail['terminal_category'], 'pipeline_failed')
                self.assertNotIn(secret, json.dumps(result))
                self.assertNotIn(secret, str(logs.output))

    def test_unexpected_exception_has_safe_internal_frames_and_nonzero_exit(self):
        stderr = io.StringIO()
        with patch.object(Execution, 'run_task', side_effect=RuntimeError('private-token')), \
                redirect_stderr(stderr), self.assertLogs(level='WARNING') as logs:
            code = api.worker_main(self.path)
        self.assertEqual(code, api.EXIT_EXCEPTION)
        result = json.loads(self.path.read_text())
        self.assertEqual(result['status'], 'FAILED')
        self.assertEqual(result['diagnostics']['terminal_category'], 'worker_exception')
        self.assertIn('finished_at', result)
        self.assertIn('RuntimeError', stderr.getvalue())
        self.assertIn('frames', stderr.getvalue())
        self.assertNotIn('private-token', stderr.getvalue() + str(logs.output) + json.dumps(result))

    def test_worker_persistence_failure_exits_nonzero_and_is_reconciled(self):
        with patch.object(Execution, 'run_task', return_value=RunResult(True, 'test', None, None, 'done')), \
                patch.object(api, 'save_record', side_effect=[None, OSError('private-path')]), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(api.worker_main(self.path), api.EXIT_EXCEPTION)
        self.assertEqual(api.load_record(self.path)['status'], 'RUNNING')
        service = api.ExecutionAPI(self.root)
        self.addCleanup(service.close)
        self.assertEqual(service.get(self.record['run_id'])['error'], 'EXECUTION_INTERRUPTED_REVIEW_REQUIRED')

    def test_historical_record_and_false_session_preserve_engine_call(self):
        self.assertNotIn('fresh_session', api.load_record(self.path))
        for extra in ({}, {'fresh_session': False}):
            atomic_json(self.path, {**self.record, **extra})
            with patch.object(Execution, 'run_task', return_value=RunResult(True, 'test', None, None, 'done')) as run:
                self.assertEqual(api.worker_main(self.path), api.EXIT_OK)
            self.assertEqual(run.call_args.kwargs, {})

    def test_worker_entrypoint_process_exit_matches_persisted_terminal_outcome(self):
        code = '''
import json, os, runpy, sys
from unittest.mock import patch
import test_execution as fixture
from flowforge_execution import Execution
from flowforge_models import RunResult
case = fixture.ExecutionTests()
case.setUp()
mode = sys.argv[1]
def run(*args, **kwargs):
    if mode == 'exception':
        raise RuntimeError('private-worker-secret')
    return RunResult(mode == 'done', 'test', 'ses_fixture', None, 'fixture', 'execution', 'attempt')
sys.argv = [fixture.api.__file__, '--worker', case.record['run_id']]
try:
    with patch.object(Execution, 'run_task', side_effect=run), \\
         patch('flowforge_config.resolve_context', return_value=case.context), \\
         patch.dict(os.environ, {'FLOWFORGE_EXECUTION_STATE': str(case.root)}):
        runpy.run_path(fixture.api.__file__, run_name='__main__')
except SystemExit as stopped:
    print(case.path.read_text())
    case.doCleanups()
    sys.exit(stopped.code)
'''
        for mode, expected in (('done', 0), ('failed', 1), ('exception', 2)):
            with self.subTest(mode=mode):
                process = subprocess.run([sys.executable, '-c', code, mode],
                    cwd=Path(__file__).parent, capture_output=True, text=True, timeout=15)
                self.assertEqual(process.returncode, expected, process.stderr)
                record = json.loads(process.stdout)
                self.assertEqual(record['status'], 'DONE' if mode == 'done' else 'FAILED')
                self.assertIn('finished_at', record)
                self.assertNotIn('private-worker-secret', process.stderr + process.stdout)

    def test_execution_conflicts_with_host_runner_lease(self):
        lease = Execution.open(self.context)
        try:
            api.run_record(self.path)
        finally:
            lease.close()
        self.assertEqual(json.loads(self.path.read_text())['error'], 'WORKFLOW_BUSY')
        self.assertEqual(read_tasks_jsonl(self.queue)[0]['status'], 'todo')

    def test_malformed_and_unscoped_execution_inputs_fail(self):
        for payload in ({'workflow': 'task-analysis', 'input': self.payload['input']},
                        {'workflow': 'task-execution', 'input': {**self.payload['input'], 'command': 'anything'}},
                        {'workflow': 'task-execution', 'input': {**self.payload['input'], 'project': 'other'}}):
            with self.subTest(payload=payload), self.assertRaises(api.Failure):
                api.validate_request(payload)

    def test_restart_marks_interrupted_record_without_replaying(self):
        with patch.object(api.subprocess, 'Popen') as spawn:
            service = api.ExecutionAPI(self.root)
            self.addCleanup(service.close)
        spawn.assert_not_called()
        self.assertEqual(service.get(self.record['run_id'])['error'], 'EXECUTION_INTERRUPTED_REVIEW_REQUIRED')

    def test_corrupt_record_fails_startup_without_overwrite(self):
        self.path.write_text('{broken')
        with self.assertRaises(ValueError):
            api.ExecutionAPI(self.root)
        self.assertEqual(self.path.read_text(), '{broken')

    def test_submit_claims_durably_and_serializes_attempts(self):
        state = self.root / 'service'
        service = api.ExecutionAPI(state)
        self.addCleanup(service.close)
        exited = threading.Event()
        with patch.object(api.subprocess, 'Popen') as spawn:
            spawn.return_value.poll.return_value = None
            spawn.return_value.wait.side_effect = lambda **_: exited.wait(5) and 0
            record = service.submit(self.payload)
            self.assertTrue((state/(record['run_id']+'.json')).is_file())
            with self.assertRaisesRegex(api.Failure, 'WORKFLOW_BUSY'):
                service.submit(self.payload)
            spawn.return_value.poll.return_value = 0
            exited.set()
        self.assertEqual(spawn.call_count, 1)

    def service(self):
        service = api.ExecutionAPI(self.root / 'service')
        self.addCleanup(service.close)
        return service

    def launch(self, service, status='DONE', mode='immediate'):
        children = []
        def spawn(command, **kwargs):
            run_id = command[-1]
            path = service.state / (run_id + '.json')
            self.assertEqual(api.load_record(path)['status'], 'RUNNING')
            self.assertEqual(kwargs['user'], 1000)
            self.assertEqual(kwargs['group'], 1000)
            self.assertEqual(kwargs['extra_groups'], ())
            self.assertTrue(kwargs['start_new_session'])
            self.assertEqual(kwargs['pass_fds'], (service.singleton.fileno(),))
            self.assertNotIn('FLOWFORGE_EXECUTION_TOKEN', kwargs['env'])
            # Local fixture keeps the test user's identity. Production launch
            # arguments above must retain isolation unchanged.
            for key in ('user', 'group', 'extra_groups'):
                kwargs.pop(key)
            child = POPEN([sys.executable, '-c', WORKER, str(path), status, mode], **kwargs)
            children.append(child)
            return child
        with patch.object(api.subprocess, 'Popen', side_effect=spawn), \
                patch.object(api, 'preflight', return_value={'ok': True}), \
                patch.dict(os.environ, {'FLOWFORGE_EXECUTION_TOKEN': 'fixture-secret'}):
            record = service.submit(self.payload)
        return record, children[0]

    def drained(self, service):
        with service.changed:
            self.assertTrue(service.changed.wait_for(lambda: not service.children, timeout=5))

    def ready(self, service, record):
        path = service.state / (record['run_id'] + '.ready')
        deadline = time.monotonic() + 5
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(path.exists())

    def test_real_worker_terminal_records_reaped_without_status_requests(self):
        service = self.service()
        for status in ('DONE', 'FAILED'):
            with self.subTest(status=status):
                record, child = self.launch(service, status)
                self.drained(service)  # No get(), poll(), or wait() by the test.
                self.assertEqual(child.returncode, 0)
                with self.assertRaises(ChildProcessError):
                    os.waitpid(child.pid, os.WNOHANG)
                result = service.get(record['run_id'])  # First status after exit.
                self.assertEqual(result['status'], status)
                self.assertEqual(result['finished_at'], 123)
                self.assertEqual(result['error'], 'fixture-error' if status == 'FAILED' else None)

    def test_fresh_submission_retains_exact_flag_in_worker_record(self):
        write_tasks_jsonl(self.queue, [{'id': 'test', 'task_file': str(self.task), 'status': 'failed'}])
        self.payload['input']['fresh_session'] = True
        service = self.service()
        record, _ = self.launch(service, 'DONE', 'gated')
        self.assertTrue(record['fresh_session'])
        self.assertTrue(api.load_record(service.state / (record['run_id'] + '.json'))['fresh_session'])
        (service.state / (record['run_id'] + '.release')).touch()
        self.drained(service)
        self.assertTrue(service.get(record['run_id'])['fresh_session'])

    def test_real_worker_exit_without_terminal_record_requires_review(self):
        service = self.service()
        record, child = self.launch(service, 'RUNNING')
        self.drained(service)
        self.assertEqual(child.returncode, 0)
        result = service.get(record['run_id'])
        self.assertEqual(result['status'], 'FAILED')
        self.assertEqual(result['error'], 'EXECUTION_INTERRUPTED_REVIEW_REQUIRED')
        self.assertIn('finished_at', result)

    def test_sequential_workers_do_not_accumulate_handles(self):
        service = self.service()
        for _ in range(8):
            self.launch(service)
            self.drained(service)
        self.assertEqual(service.children, {})

    def test_concurrent_status_requests_preserve_worker_terminal_record(self):
        service = self.service()
        record, _ = self.launch(service, 'FAILED', 'gated')
        self.ready(service, record)
        barrier = threading.Barrier(9)
        def read():
            barrier.wait(timeout=5)
            return [service.get(record['run_id'])['status'] for _ in range(40)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            readers = [pool.submit(read) for _ in range(8)]
            barrier.wait(timeout=5)
            (service.state / (record['run_id'] + '.release')).touch()
            for reader in readers:
                self.assertLessEqual(set(reader.result(timeout=5)), {'RUNNING', 'FAILED'})
        self.drained(service)
        self.assertEqual(service.get(record['run_id'])['error'], 'fixture-error')

    def test_concurrent_submissions_allow_only_one_worker(self):
        service = self.service()
        # Hold the winning worker alive until every submission has returned.
        original = POPEN
        children = []
        def spawn(command, **kwargs):
            for key in ('user', 'group', 'extra_groups'):
                kwargs.pop(key)
            path = service.state / (command[-1] + '.json')
            child = original([sys.executable, '-c', WORKER, str(path), 'DONE', 'gated'], **kwargs)
            children.append(child)
            return child
        barrier = threading.Barrier(8)
        def submit():
            barrier.wait(timeout=5)
            try:
                return service.submit(self.payload)
            except api.Failure as error:
                return error.code
        with patch.object(api.subprocess, 'Popen', side_effect=spawn), \
                patch.object(api, 'preflight', return_value={'ok': True}), \
                ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: submit(), range(8)))
        self.assertEqual(results.count('WORKFLOW_BUSY'), 7)
        self.assertEqual(len(children), 1)
        record = next(result for result in results if isinstance(result, dict))
        (service.state / (record['run_id'] + '.release')).touch()
        self.drained(service)

    def test_shutdown_terminates_active_worker_and_stops_reaper(self):
        for mode, expected in (('graceful', 0), ('ignore', -signal.SIGKILL)):
            with self.subTest(mode=mode):
                service = self.service()
                record, child = self.launch(service, 'RUNNING', mode)
                self.ready(service, record)
                with patch.object(api, 'SHUTDOWN_GRACE_SECONDS', 0.1):
                    service.close()
                self.assertEqual(child.returncode, expected)
                self.assertFalse(service.reaper.is_alive())
                self.assertEqual(service.children, {})
                self.assertTrue(service.singleton.closed)
                self.assertEqual(service.get(record['run_id'])['error'],
                                 'EXECUTION_INTERRUPTED_REVIEW_REQUIRED')
                with self.assertRaisesRegex(api.Failure, 'EXECUTION_SERVICE_FAILED'):
                    service.submit(self.payload)

    def test_shutdown_completed_worker_and_idle_service_is_idempotent(self):
        service = self.service()
        record, _ = self.launch(service)
        self.drained(service)
        service.close()
        service.close()
        self.assertEqual(service.get(record['run_id'])['status'], 'DONE')
        self.assertFalse(service.reaper.is_alive())

    def test_shutdown_rejects_submissions_while_waiting_and_retains_singleton(self):
        service = self.service()
        record, child = self.launch(service, 'RUNNING', 'ignore')
        self.ready(service, record)
        signalling = threading.Event()
        release = threading.Event()
        real_signal = service._signal_worker
        def signal_worker(child, sig):
            if sig == signal.SIGTERM:
                signalling.set()
                self.assertTrue(release.wait(5))
            real_signal(child, sig)
        with patch.object(service, '_signal_worker', side_effect=signal_worker), \
                patch.object(api, 'SHUTDOWN_GRACE_SECONDS', 0.1), \
                ThreadPoolExecutor(max_workers=1) as pool:
            closing = pool.submit(service.close)
            try:
                self.assertTrue(signalling.wait(5))
                with self.assertRaisesRegex(api.Failure, 'EXECUTION_SERVICE_FAILED'):
                    service.submit(self.payload)
                with self.assertRaisesRegex(api.Failure, 'EXECUTION_SERVICE_ALREADY_RUNNING'):
                    api.ExecutionAPI(service.state)
                self.assertFalse(service.singleton.closed)
                self.assertEqual(os.getpgid(child.pid), child.pid)
            finally:
                release.set()
            closing.result(timeout=5)
        replacement = api.ExecutionAPI(service.state)
        replacement.close()

    def test_reconciliation_storage_error_fails_closed_but_reaps_worker(self):
        service = self.service()
        record, child = self.launch(service, 'RUNNING', 'gated')
        self.ready(service, record)
        with patch.object(api, 'save_record', side_effect=OSError('fixture')):
            (service.state / (record['run_id'] + '.release')).touch()
            self.drained(service)
        self.assertEqual(child.returncode, 0)
        with self.assertRaisesRegex(api.Failure, 'EXECUTION_SERVICE_FAILED'):
            service.submit(self.payload)

    def test_internal_http_authentication_precedes_execution(self):
        token = 'x' * 32
        statuses = []
        def make_server(address, handler):
            def serve_forever():
                for authorization in ('', 'Bearer wrong', 'Bearer ' + token):
                    request = handler.__new__(handler)
                    request.command, request.path = 'POST', '/run'
                    raw = json.dumps(self.payload).encode()
                    request.headers = {'Authorization': authorization, 'Content-Length': str(len(raw))}
                    request.rfile = io.BytesIO(raw)
                    request.reply = lambda status, value: statuses.append(status)
                    request.dispatch()
                raise KeyboardInterrupt
            server.serve_forever.side_effect = serve_forever
            return server
        from unittest.mock import Mock
        server = Mock()
        with patch.object(api, 'ExecutionAPI') as service, \
                patch.object(api, 'ThreadingHTTPServer', side_effect=make_server), \
                patch.object(api.signal, 'signal'), patch.object(api.os, 'getuid', return_value=0), \
                patch.object(api.os, 'umask'), \
                patch.dict(os.environ, {'FLOWFORGE_EXECUTION_TOKEN': token}):
            api.serve()
            service.return_value.submit.assert_called_once_with(self.payload)
            service.return_value.close.assert_called_once()
        self.assertEqual(statuses, [401, 401, 200])

    def test_http_startup_failure_closes_lifecycle_thread(self):
        service = self.service()
        with patch.object(api, 'ExecutionAPI', return_value=service), \
                patch.object(api, 'ThreadingHTTPServer', side_effect=OSError('fixture bind failure')), \
                patch.object(api.os, 'getuid', return_value=0), patch.object(api.os, 'umask'), \
                patch.dict(os.environ, {'FLOWFORGE_EXECUTION_TOKEN': 'x' * 32}):
            with self.assertRaisesRegex(OSError, 'fixture bind failure'):
                api.serve()
        self.assertFalse(service.reaper.is_alive())
        self.assertTrue(service.singleton.closed)

    def test_worker_claim_cannot_replay_a_finalized_attempt(self):
        self.task.write_text('Changed after approval')
        api.run_record(self.path)
        before = self.queue.read_bytes()
        with self.assertRaisesRegex(api.Failure, 'EXECUTION_ALREADY_CLAIMED'):
            api.run_record(self.path)
        self.assertEqual(self.queue.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
