"""Deployment boundary checks; native execution behavior is tested in FlowForge."""

from pathlib import Path
import unittest


class ExecutionBoundaryTests(unittest.TestCase):
    def test_executor_runs_native_service_with_separate_permissions(self):
        root = Path(__file__).resolve().parents[1]
        dockerfile = (Path(__file__).with_name('Dockerfile.execution')).read_text()
        self.assertIn('CMD ["python3", "-m", "flowforge_service"]', dockerfile)
        self.assertNotIn('COPY', dockerfile.replace('COPY --from=', 'FROM-STAGE '))
        compose = (root / 'hermes/docker-compose.yml').read_text()
        execution = compose.split('  flowforge-execute:\n')[1].split('  telegram-approvals:\n')[0]
        planner = compose.split('  flowforge-api:\n')[1].split('  flowforge-execute:\n')[0]
        self.assertIn('FLOWFORGE_EXECUTION_PROJECTS: mentory', execution)
        self.assertIn('FLOWFORGE_EXECUTION_TOKEN:', execution)
        self.assertNotIn('FLOWFORGE_EXECUTION_TOKEN:', planner)
        self.assertIn('FLOWFORGE_TOKEN:', planner)
        self.assertIn(':/source/project:ro', planner)
        self.assertIn(':/source/queue:ro', planner)
        self.assertIn(':/runner:ro', execution)
        self.assertIn('/tmp/flowforge-locks-1000:/tmp/flowforge-locks-1000', execution)
        for service in (planner, execution):
            self.assertNotIn('docker.sock', service)
            self.assertNotIn('APPROVER_TOKEN', service)
        self.assertIn('user: "0:0"', execution)
        self.assertIn('cap_drop: [ALL]', execution)
        self.assertIn('no-new-privileges:true', execution)


if __name__ == '__main__':
    unittest.main()
