"""Inspect legacy data or write a corrected COPY; original prediction archive stays untouched."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from config import DB_PATH
from db import init_db

UNSAFE_H2H = """EXISTS (
    SELECT 1 FROM matches m WHERE m.id=head_to_head.match_id
    AND (julianday(head_to_head.past_date) IS NULL
         OR date(head_to_head.past_date) >= date(m.kickoff_utc))
)"""
INVALID_EVALUATION = """NOT EXISTS (
    SELECT 1 FROM predictions p JOIN matches m ON m.id=p.match_id
    WHERE p.id=evaluations.prediction_id AND m.id=evaluations.match_id
      AND julianday(p.created_at) < julianday(m.kickoff_utc)
      AND julianday(p.created_at) >= julianday(COALESCE(json_extract(m.ext_ids,'$.prediction_valid_after'),'0001-01-01'))
      AND p.model_source NOT LIKE '%backfill%' AND p.model_source NOT LIKE '%live%' AND p.model_source != 'invalidated-fixture'
)"""


def inspect(source: Path = DB_PATH) -> dict[str, int]:
    with closing(sqlite3.connect(f'file:{source.resolve().as_posix()}?mode=ro', uri=True)) as conn:
        return {
            'unsafe_h2h': conn.execute(f'SELECT count(*) FROM head_to_head WHERE {UNSAFE_H2H}').fetchone()[0],
            'unverified_availability': conn.execute('SELECT count(*) FROM availability').fetchone()[0],
            'invalid_evaluations': conn.execute(f'SELECT count(*) FROM evaluations WHERE {INVALID_EVALUATION}').fetchone()[0],
            'legacy_backtests': conn.execute('SELECT count(*) FROM backtest_results').fetchone()[0],
        }


def repair_copy(source: Path, output: Path) -> dict[str, int]:
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise ValueError('Repair output must differ from source archive')
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    plan = inspect(source)
    # Exclusive creation prevents accidental replacement, including from a concurrent invocation.
    output.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(f'file:{source.as_posix()}?mode=ro', uri=True)) as original, closing(sqlite3.connect(output)) as corrected:
            original.backup(corrected)
        init_db(output)
        with closing(sqlite3.connect(output)) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            with conn:
                conn.execute(f'DELETE FROM head_to_head WHERE {UNSAFE_H2H}')
                # No roster/status provenance exists in this schema; legacy news guesses are not facts.
                conn.execute('DELETE FROM availability')
                conn.execute(f'DELETE FROM evaluations WHERE {INVALID_EVALUATION}')
                conn.execute('DELETE FROM backtest_results')
                conn.execute('UPDATE predictions SET is_latest=0')
                conn.execute('''UPDATE predictions SET is_latest=1 WHERE id IN (
                    SELECT (SELECT p.id FROM predictions p WHERE p.match_id=m.id
                      AND julianday(p.created_at)<julianday(m.kickoff_utc)
                      AND julianday(p.created_at)>=julianday(COALESCE(json_extract(m.ext_ids,'$.prediction_valid_after'),'0001-01-01'))
                      AND p.model_source NOT LIKE '%backfill%' AND p.model_source NOT LIKE '%live%' AND p.model_source != 'invalidated-fixture'
                      ORDER BY julianday(p.created_at) DESC,p.id DESC LIMIT 1) FROM matches m
                )''')
            if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise RuntimeError('Corrected copy failed foreign key check')
            conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            conn.execute('PRAGMA journal_mode=DELETE')
        return plan
    except Exception:
        for suffix in ('', '-wal', '-shm'):
            Path(str(output) + suffix).unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DB_PATH)
    parser.add_argument('--output', type=Path, help='Without this, inspect only; no changes are made')
    args = parser.parse_args()
    print(json.dumps(repair_copy(args.source, args.output) if args.output else inspect(args.source), sort_keys=True))
