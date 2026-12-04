"""Pipeline entrypoints must remain prospective and offer a bounded lineup refresh."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_all


class RunnerTests(unittest.TestCase):
    def run_pipeline(self, args):
        with patch.object(sys, 'argv', ['run_all.py', *args]), patch.object(run_all, 'init_db'), patch.object(run_all.backtest, 'run_backtest'), patch.object(run_all.ingest_fixtures, 'run') as fixtures, patch.object(run_all.ingest_squads_news, 'run') as news, patch.object(run_all.ingest_squads_news, 'refresh_lineups') as lineups, patch.object(run_all.predict, 'run') as prediction, patch.object(run_all.evaluate, 'run'), patch.object(run_all, 'sync_all_to_supabase'):
            run_all.main()
            return fixtures.call_args, news.call_count, lineups.call_args, prediction.call_args

    def test_full_pipeline_never_backfills_finished(self):
        _, _, _, prediction = self.run_pipeline(['--skip-backtest'])
        self.assertIs(prediction.kwargs['include_recent_finished'], False)

    def test_lineup_mode_refreshes_imminent_without_full_news(self):
        fixtures, news_count, lineups, prediction = self.run_pipeline(['--skip-backtest', '--lineups-only'])
        self.assertEqual(fixtures.kwargs, {'days_back': 0, 'days_ahead': 1, 'fixtures_only': True})
        self.assertEqual(news_count, 0)
        self.assertEqual(lineups.kwargs, {'only_imminent': True})
        self.assertIs(prediction.kwargs['include_recent_finished'], False)


if __name__ == '__main__':
    unittest.main()
