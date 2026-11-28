"""Production execution tests: disposable queue/workspace, no model or real task."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

RUNNER = Path(__file__).resolve().parents[3] / 'flow-forge'
sys.path.insert(0, str(RUNNER))
spec = importlib.util.spec_from_file_location('execution_api', Path(__file__).with_name('execution.py'))
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

from flowforge_config import RuntimeContext
from flowforge_execution import Execution
from flowforge_storage import atomic_json, read_tasks_jsonl, write_tasks_jsonl
import pipeline_runner as pr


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
            (kwargs['files'][0].parent / names[kwargs['agent']]).write_text('Verified fixture output')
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
        with patch.object(api.subprocess, 'Popen') as spawn:
            spawn.return_value.poll.return_value = None
            record = service.submit(self.payload)
            self.assertTrue((state/(record['run_id']+'.json')).is_file())
            with self.assertRaisesRegex(api.Failure, 'WORKFLOW_BUSY'):
                service.submit(self.payload)
            spawn.return_value.poll.return_value = 0
        self.assertEqual(spawn.call_count, 1)

    def test_worker_claim_cannot_replay_a_finalized_attempt(self):
        self.task.write_text('Changed after approval')
        api.run_record(self.path)
        before = self.queue.read_bytes()
        with self.assertRaisesRegex(api.Failure, 'EXECUTION_ALREADY_CLAIMED'):
            api.run_record(self.path)
        self.assertEqual(self.queue.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
