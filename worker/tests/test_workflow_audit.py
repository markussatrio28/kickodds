"""CI must serialize writers, recover state, and verify changes before publication."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class WorkflowSafetyTests(unittest.TestCase):
    def test_writers_share_concurrency_and_restore_before_pipeline(self):
        for name in ['update_all.yml', 'backtest.yml']:
            source = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            with self.subTest(workflow=name):
                self.assertIn('group: kickodds-state-writer', source)
                self.assertIn('cancel-in-progress: false', source)
                self.assertIn('python state.py', source)
                self.assertLess(source.index('python state.py'), source.index('python run_all.py') if name == 'update_all.yml' else source.index('python -m model.backtest'))
                self.assertIn('actions/upload-artifact@', source)
                self.assertIn('if: failure()', source)

    def test_pull_requests_have_offline_quality_gate(self):
        path = ROOT / '.github/workflows/quality.yml'
        self.assertTrue(path.exists(), 'No pull request quality gate')
        source = path.read_text(encoding='utf-8')
        for command in ['pull_request:', 'python tests/run_offline.py', 'npm ci', 'npm test', 'npm run lint', 'npm run build']:
            self.assertIn(command, source)
        self.assertNotIn('secrets.', source)

    def test_job_env_does_not_use_step_only_runner_context(self):
        source = (ROOT / '.github/workflows/quality.yml').read_text(encoding='utf-8')
        job_setup = source.split('    steps:', 1)[0]
        self.assertNotIn('${{ runner.', job_setup)
        self.assertIn('KICKODDS_DB_PATH: /tmp/kickodds-tests.db', job_setup)


if __name__ == '__main__':
    unittest.main()
