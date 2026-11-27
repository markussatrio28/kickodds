"""Run the full KickOdds data + backtest + prediction + evaluation pipeline end-to-end."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure worker dir is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from db import init_db, sync_all_to_supabase
import ingest_fixtures
import ingest_squads_news
import predict
import evaluate
from model import backtest


def main() -> None:
    skip_bt = "--skip-backtest" in sys.argv
    force = "--force" in sys.argv
    print("=== KickOdds Full Pipeline ===")
    init_db()
    if not skip_bt:
        backtest.run_backtest(save_to_db=True)
    ingest_fixtures.run(days_back=3, days_ahead=7)
    ingest_squads_news.run(only_lineups=False)
    predict.run(include_recent_finished=True, force=force)
    evaluate.run()
    sync_all_to_supabase()
    print("=== Pipeline Complete ===")


if __name__ == "__main__":
    main()
