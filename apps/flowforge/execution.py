"""Authenticated, one-task facade over the production FlowForge batch runner.

Separate from isolated planning: this service can change the allowlisted workspace
and real queue. The gateway owns user approvals; this internal API has its own token.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import inspect
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.environ.get('FLOWFORGE_RUNNER_DIR', '/runner'))

from flowforge_config import resolve_context
from flowforge_execution import Execution, preflight
from flowforge_storage import atomic_json, file_transaction, find_task_index, read_tasks_jsonl

RUN_ID = re.compile(r'execution-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,100}')
STATE = Path(os.environ.get('FLOWFORGE_EXECUTION_STATE', '/state'))
SHUTDOWN_GRACE_SECONDS = 15
# Process diagnostics only. The persisted record remains authoritative.
EXIT_OK, EXIT_FAILED, EXIT_EXCEPTION = 0, 1, 2


class Failure(Exception):
    def __init__(self, code: str, status: int = 400) -> None:
        self.code, self.status = code, status


def require(ok: object, code: str = 'INVALID_INPUT', status: int = 400) -> None:
    if not ok:
        raise Failure(code, status)


def validate_request(payload: object) -> dict:
    require(isinstance(payload, dict) and set(payload) == {'workflow', 'input'})
    require(payload['workflow'] == 'task-execution', 'WORKFLOW_NOT_ALLOWED', 403)
    data = payload['input']
    require(isinstance(data, dict) and {'project', 'task_id', 'task_sha256'} <= set(data)
            <= {'project', 'task_id', 'task_sha256', 'fresh_session'})
    require(data['project'] == 'mentory', 'PROJECT_NOT_ALLOWED', 403)
    require(isinstance(data['task_id'], str) and IDENTIFIER.fullmatch(data['task_id']))
    require(isinstance(data['task_sha256'], str) and re.fullmatch('[0-9a-f]{64}', data['task_sha256']))
    require('fresh_session' not in data or type(data['fresh_session']) is bool)
    return data


def checked_task(context, data: dict) -> dict:
    rows = read_tasks_jsonl(context.tasks_file)
    index = find_task_index(rows, data['task_id'])
    require(index is not None, 'TASK_NOT_FOUND', 404)
    task = rows[index]
    source = Path(task['task_file']).resolve()
    require(source.is_relative_to(context.workspace), 'TASK_OUTSIDE_PROJECT', 403)
    require(source.is_file(), 'TASK_SOURCE_MISSING', 409)
    require(task.get('status') in ('todo', 'failed'), 'TASK_NOT_EXECUTABLE', 409)
    require(hashlib.sha256(source.read_bytes()).hexdigest() == data['task_sha256'],
            'TASK_CHANGED_REVIEW_AGAIN', 409)
    require(not data.get('fresh_session') or task.get('status') == 'failed',
            'FRESH_SESSION_REQUIRES_FAILED_TASK', 409)
    return task


def load_record(path: Path) -> dict:
    value = json.loads(path.read_text())
    require(isinstance(value, dict) and type(value.get('schema_version')) is int and value.get('schema_version') == 1 and
            RUN_ID.fullmatch(str(value.get('run_id', ''))) and
            value.get('status') in ('RUNNING', 'DONE', 'FAILED') and
            value.get('workflow') == 'task-execution' and value.get('project') == 'mentory',
            'INVALID_EXECUTION_STATE', 503)
    validate_request({'workflow': value['workflow'], 'input': {
        key: value[key] for key in ('project', 'task_id', 'task_sha256', 'fresh_session') if key in value}})
    return value


def supports_fresh_session() -> bool:
    parameter = inspect.signature(Execution.run_task).parameters.get('fresh_session')
    return parameter is not None and parameter.kind in (
        inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)


def log_exception(error: Exception) -> None:
    """No exception text, source lines, locals, request values, or absolute paths."""
    frames = traceback.extract_tb(error.__traceback__)[-12:]
    locations = [{'file': Path(frame.filename).name, 'function': frame.name, 'line': frame.lineno}
                 for frame in frames]
    print(json.dumps({'event': 'execution_worker_exception', 'type': type(error).__name__,
                      'frames': locations}), file=sys.stderr, flush=True)


class Diagnostics:
    """Project only structured evidence; tool failures never determine terminal outcome."""
    def __init__(self, steps):
        self.stages = {step['label']: step['id'] for step in steps
                       if IDENTIFIER.fullmatch(step['id'])}
        self.categories = deque(maxlen=5)
        self.attempt = None
        self.session = None
        self.unexpected = False

    def observe(self, event):
        from flowforge_opencode import tool_failure_from_event
        kind = event.get('kind')
        if kind == 'run_start':
            self.attempt = self.identifier(event.get('attempt_id'), r'[A-Za-z0-9_-]{1,200}')
        if kind in ('session', 'run_done'):
            self.session = self.identifier(event.get('session_id'), r'ses[_-][A-Za-z0-9_-]{1,96}')
        if kind == 'opencode_event' and isinstance(event.get('event'), dict):
            failure = tool_failure_from_event(event['event'], None)
            if failure and failure['category'] in ('permission_denied', 'tool_error'):
                self.categories.append(failure['category'])

    @staticmethod
    def identifier(value, pattern):
        return value if isinstance(value, str) and re.fullmatch(pattern, value) else None

    def snapshot(self, result=None):
        value = {'recent_tool_failure_categories': list(self.categories)}
        attempt = self.identifier(getattr(result, 'attempt_id', None), r'[A-Za-z0-9_-]{1,200}') or self.attempt
        session = self.identifier(getattr(result, 'session_id', None), r'ses[_-][A-Za-z0-9_-]{1,96}') or self.session
        if attempt:
            value['attempt_id'] = attempt
        if session:
            value['session_id'] = session
        if result is not None and not result.ok:
            stage = self.stages.get(result.stage)
            if stage:
                value['failed_stage'] = stage
            # The engine has no typed terminal cause. Do not guess from error text
            # or attribute a terminal failure to preceding recoverable tool errors.
            value.update(terminal_category='pipeline_failed',
                         summary='The engine reported task failure; review the attempt before retrying.')
        return value


def configure_native(context) -> None:
    if os.environ.get('FLOWFORGE_EXECUTION_SERENA') == 'true':
        os.environ['OPENCODE_CONFIG_CONTENT'] = json.dumps({
            'autoupdate': False,
            'provider': {'zai-coding-plan': {'options': {
                'apiKey': '{env:GLM_API_KEY}', 'baseURL': 'https://api.z.ai/api/coding/paas/v4'}}},
            'mcp': {'serena': {'type': 'local', 'enabled': True,
                'command': ['uvx', '--from', 'git+https://github.com/oraios/serena',
                            'serena', 'start-mcp-server', '--enable-web-dashboard=false',
                            '--project', str(context.workspace)]}},
        })


def save_record(path: Path, value: dict) -> None:
    atomic_json(path, value)
    if os.getuid() == 0:
        os.chown(path, 1000, 1000)


def run_record(path: Path) -> int:
    """Execute through the same batch, execution lease and engine as the CLI."""
    import headless_runner as hr
    from notifications import build_notifier
    from flowforge_opencode import RunControl

    with file_transaction(path):
        record = load_record(path)
        require(record['status'] == 'RUNNING' and not record.get('worker_claimed'),
                'EXECUTION_ALREADY_CLAIMED', 409)
        record['worker_claimed'] = True
        save_record(path, record)
    os.environ.pop('FLOWFORGE_EXECUTION_TOKEN', None)
    lease = None
    old_handler = None
    diagnostics = None
    unexpected = False
    try:
        context = resolve_context(record['project'])
        require(not record.get('fresh_session') or supports_fresh_session(),
                'FRESH_SESSION_UNSUPPORTED', 503)
        configure_native(context)
        lease = Execution.open(context)
        require(lease is not None, 'WORKFLOW_BUSY', 409)
        # Reject changed inputs before recovery or any queue mutation.
        task = checked_task(context, record)
        report = preflight(context, record['task_id'], comprehensive=False)
        require(report['ok'], 'EXECUTION_PREFLIGHT_FAILED', 409)
        diagnostics = Diagnostics(context.steps(task))
        def run_task(task_id, callback):
            def observe(event):
                diagnostics.observe(event)
                # The batch tracker logs error text. Give it only a fixed message;
                # raw provider/tool payloads remain inside the engine boundary.
                if event.get('kind') == 'error':
                    callback({'kind': 'error', 'text': 'Execution pipeline reported an error'})
                elif event.get('kind') != 'opencode_event':
                    callback(event)
            try:
                result = lease.run_task(task_id, observe, control,
                                        **({'fresh_session': True} if record.get('fresh_session') else {}))
            except Exception as error:
                diagnostics.unexpected = True
                log_exception(error)
                # run_batch catches and logs exceptions; do not hand it the cause.
                raise Failure('EXECUTION_WORKER_EXCEPTION', 503) from None
            record['diagnostics'] = diagnostics.snapshot(result)
            return replace(result, message='Task completed' if result.ok else 'Task failed')
        control = RunControl()
        if threading.current_thread() is threading.main_thread():
            old_handler = signal.signal(signal.SIGTERM, lambda *_: threading.Thread(
                target=control.request_stop, daemon=True).start())
        outcome = hr.run_batch(
            hr.BatchConfig(1, context.stop_on_failure, context.max_runtime),
            build_notifier(context.notification_env), task_id=record['task_id'],
            run_task=run_task,
            context=context, execution=lease, quiet=True,
        )
        record.update(status='DONE' if outcome.exit_code == 0 and outcome.completed == 1 else 'FAILED',
                      completed=outcome.completed, failed=outcome.failed, reason=outcome.reason,
                      error=None if outcome.exit_code == 0 and outcome.completed == 1
                      else 'EXECUTION_PIPELINE_FAILED')
        unexpected = diagnostics.unexpected
    except Exception as error:
        unexpected = not isinstance(error, Failure)
        if unexpected:
            log_exception(error)
        record.update(status='FAILED', error=error.code if isinstance(error, Failure)
                      else 'EXECUTION_PIPELINE_FAILED')
    finally:
        if lease is not None:
            try:
                lease.close()
            except Exception as error:
                log_exception(error)
                unexpected = True
                record.update(status='FAILED', error='EXECUTION_PIPELINE_FAILED')
        if old_handler is not None:
            signal.signal(signal.SIGTERM, old_handler)
        if record['status'] == 'FAILED':
            detail = record.setdefault('diagnostics', diagnostics.snapshot() if diagnostics else {})
            if unexpected:
                detail.update(terminal_category='worker_exception',
                              summary='An unexpected worker exception occurred; operator review is required.')
            elif 'terminal_category' not in detail:
                detail.update(terminal_category='execution_rejected',
                              summary='Execution did not complete; review the error code before retrying.')
        record['finished_at'] = time.time()
        with file_transaction(path):
            save_record(path, record)
    return EXIT_EXCEPTION if unexpected else EXIT_OK if record['status'] == 'DONE' else EXIT_FAILED


class ExecutionAPI:
    def __init__(self, state: Path) -> None:
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state = state
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.close_lock = threading.Lock()
        self.closing = False
        self.lifecycle_failed = False
        self.children: dict[str, subprocess.Popen] = {}
        self.singleton = (state / 'service.lock').open('a+')
        try:
            fcntl.flock(self.singleton, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.singleton.close()
            raise Failure('EXECUTION_SERVICE_ALREADY_RUNNING', 409) from None
        try:
            for path in state.glob('execution-*.json'):
                record = load_record(path)
                if record['status'] == 'RUNNING':
                    record.update(status='FAILED', error='EXECUTION_INTERRUPTED_REVIEW_REQUIRED',
                                  finished_at=time.time())
                    save_record(path, record)
        except BaseException:
            self.singleton.close()
            raise
        self.reaper = threading.Thread(target=self._reap, name='execution-reaper')
        try:
            self.reaper.start()
        except BaseException:
            self.singleton.close()
            raise

    def _reap(self) -> None:
        """Own worker waits independently of HTTP traffic; never infer success."""
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.children or self.closing)
                if not self.children:
                    return
                run_id, child = next(iter(self.children.items()))
            # At most one worker exists. Blocking wait consumes no polling CPU and
            # holds neither the submission mutex nor the record transaction.
            exit_code = child.wait()
            with self.changed:
                try:
                    path = self.state / (run_id + '.json')
                    with file_transaction(path):
                        record = load_record(path)
                        if record['status'] == 'RUNNING':
                            record.update(status='FAILED', error='EXECUTION_INTERRUPTED_REVIEW_REQUIRED',
                                          finished_at=time.time())
                            save_record(path, record)
                except Exception:
                    # Do not lose the reaper or allow new work after a storage
                    # failure. Restart recovery retains the existing semantics.
                    self.lifecycle_failed = True
                    print('Execution reconciliation failed; review required', file=sys.stderr, flush=True)
                finally:
                    del self.children[run_id]
                    self.changed.notify_all()
            # Exit status is diagnostic evidence, separate from task outcome.
            print(f'Execution worker {run_id} exited with code {exit_code}', file=sys.stderr, flush=True)

    def submit(self, payload: dict) -> dict:
        data = validate_request(payload)
        require(not data.get('fresh_session') or supports_fresh_session(),
                'FRESH_SESSION_UNSUPPORTED', 503)
        with self.lock:
            require(not self.closing and not self.lifecycle_failed, 'EXECUTION_SERVICE_FAILED', 503)
            require(not self.children, 'WORKFLOW_BUSY', 409)
            context = resolve_context(data['project'])
            task = checked_task(context, data)
            report = preflight(context, data['task_id'], comprehensive=False)
            require(report['ok'], 'EXECUTION_PREFLIGHT_FAILED', 409)
            run_id = 'execution-' + str(uuid.uuid4())
            record = {'schema_version': 1, 'success': True, 'run_id': run_id,
                      'workflow': 'task-execution', **data, 'status': 'RUNNING',
                      'started_at': time.time(), 'steps': [s['id'] for s in context.steps(task)],
                      'outputs': {}, 'completed': 0, 'failed': 0, 'error': None}
            path = self.state / (run_id + '.json')
            # Intent is durable before launching. Interrupted claims never auto-replay.
            save_record(path, record)
            env = dict(os.environ)
            env.pop('FLOWFORGE_EXECUTION_TOKEN', None)
            try:
                with (self.state / (run_id + '.log')).open('ab') as log:
                    if os.getuid() == 0:
                        os.fchown(log.fileno(), 1000, 1000)
                    self.children[run_id] = subprocess.Popen(
                        [sys.executable, str(Path(__file__).resolve()), '--worker', run_id],
                        env=env, stdout=log, stderr=log, start_new_session=True,
                        pass_fds=(self.singleton.fileno(),),
                        user=1000, group=1000, extra_groups=(),
                    )
                    self.changed.notify_all()
            except Exception:
                record.update(status='FAILED', error='EXECUTION_START_UNCERTAIN')
                save_record(path, record)
                raise Failure('EXECUTION_START_UNCERTAIN', 503) from None
            return record

    def get(self, run_id: str) -> dict:
        require(RUN_ID.fullmatch(run_id), 'INVALID_RUN_ID')
        path = self.state / (run_id + '.json')
        require(path.is_file(), 'RUN_NOT_FOUND', 404)
        with self.lock:
            return load_record(path)

    def close(self) -> None:
        with self.close_lock:
            with self.changed:
                self.closing = True
                children = list(self.children.values())
                self.changed.notify_all()
            for child in children:
                if child.poll() is None:
                    self._signal_worker(child, signal.SIGTERM)
                    try:
                        child.wait(timeout=SHUTDOWN_GRACE_SECONDS)
                    except subprocess.TimeoutExpired:
                        self._signal_worker(child, signal.SIGKILL)
                        child.wait()
            self.reaper.join()
            # The inherited singleton FD also fences a surviving worker if the
            # supervisor dies. Normal shutdown releases only after reaping.
            self.singleton.close()

    @staticmethod
    def _signal_worker(child: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            pass  # Worker exited between the liveness check and signal.


def serve() -> None:
    os.umask(0o077)
    require(os.getuid() == 0, 'EXECUTION_ISOLATION_REQUIRED', 503)
    token = os.environ['FLOWFORGE_EXECUTION_TOKEN']
    require(len(token) >= 32, 'INVALID_TOKEN_CONFIG', 503)
    api = ExecutionAPI(STATE)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.dispatch()

        def do_POST(self):
            self.dispatch()

        def dispatch(self):
            try:
                require(hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer '+token),
                        'UNAUTHORIZED', 401)
                if self.command == 'GET' and self.path == '/health':
                    report = preflight(resolve_context('mentory'))
                    result = {'success': True, 'ready': report['ok'], 'workflow': 'task-execution',
                              'supports_fresh_session': supports_fresh_session()}
                elif self.command == 'GET' and self.path.startswith('/runs/'):
                    result = api.get(self.path.removeprefix('/runs/'))
                else:
                    require(self.command == 'POST' and self.path == '/run', 'NOT_FOUND', 404)
                    length = int(self.headers.get('Content-Length', '0'))
                    require(0 < length <= 10000)
                    result = api.submit(json.loads(self.rfile.read(length)))
                self.reply(200, result)
            except Failure as error:
                self.reply(error.status, {'success': False, 'error': error.code})
            except Exception:
                self.reply(503, {'success': False, 'error': 'EXECUTION_SERVICE_FAILED'})

        def reply(self, status, value):
            raw = json.dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = None
    try:
        server = ThreadingHTTPServer(('0.0.0.0', 8084), Handler)
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            api.close()
        finally:
            if server is not None:
                server.server_close()


def worker_main(path: Path) -> int:
    try:
        return run_record(path)
    except Exception as error:
        # Includes claim/persistence failure. Leave absent terminal state to the
        # existing supervisor reconciliation; never fabricate completion on exit.
        log_exception(error)
        return EXIT_EXCEPTION


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        require(RUN_ID.fullmatch(sys.argv[2]), 'INVALID_RUN_ID')
        sys.exit(worker_main(STATE / (sys.argv[2] + '.json')))
    else:
        serve()
