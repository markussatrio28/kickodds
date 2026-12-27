"""Recover a cold CI runner from Supabase; never treat a missing snapshot as empty state."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile

import httpx

from config import DB_PATH
from db import _get_sb_credentials, _supabase_headers, _supabase_rest_base, _validate_prediction_input, init_db

# Local sync_checkpoints/sync_inflight never restore: first publication must verify remote IDs.
TABLES = (
    'competitions', 'teams', 'matches', 'standings', 'team_form', 'head_to_head',
    'availability', 'lineups', 'news', 'predictions', 'prediction_factors', 'prediction_inputs',
    'evaluations', 'backtest_results', 'pipeline_runs',
)


def restore(target: Path = DB_PATH, *, bootstrap: bool = False, replace: bool = False) -> dict[str, int]:
    if target.exists() and not replace:
        raise RuntimeError('Local state already exists; restore only into a new path to preserve unsynced changes')
    url, key = _get_sb_credentials()
    if not url or not key:
        raise RuntimeError('State restore requires Supabase worker credentials')
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix='kickodds-restore-', suffix='.db', dir=target.parent)
    os.close(fd)
    stage = Path(filename)
    counts: dict[str, int] = {}
    try:
        init_db(stage)
        with closing(sqlite3.connect(stage)) as conn, httpx.Client(timeout=60) as client:
            conn.execute('PRAGMA foreign_keys=OFF')
            for table in reversed(TABLES):
                conn.execute(f'DELETE FROM {table}')
            for table in TABLES:
                columns = {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}
                page_size = 25 if table == 'prediction_inputs' else 500
                offset = 0
                fetched = 0
                use_cursor = False
                last_prediction_id = 0
                order = 'prediction_id.asc' if table == 'prediction_inputs' else ('match_id.asc' if table == 'evaluations' else 'id.asc')
                headers = {**_supabase_headers(key, prefer=''), 'Accept-Encoding': 'gzip'}
                while True:
                    params: dict[str, object] = {
                        'select': '*',
                        'order': order,
                        'limit': page_size,
                        'offset': 0 if use_cursor else offset,
                    }
                    if use_cursor:
                        params['prediction_id'] = f'gt.{last_prediction_id}'
                    response = client.get(
                        f'{_supabase_rest_base(url)}/{table}',
                        headers=headers,
                        params=params,
                    )
                    if response.status_code != 200:
                        raise RuntimeError(f'State restore failed for {table}: HTTP {response.status_code}')
                    rows = response.json()
                    if not isinstance(rows, list):
                        raise RuntimeError(f'Invalid state response for {table}')
                    if not rows:
                        break
                    for row in rows:
                        if table == 'prediction_inputs':
                            if not isinstance(row, dict):
                                raise ValueError('archive row invalid')
                            _validate_prediction_input(row, conn)
                        if not isinstance(row, dict) or not set(row) <= columns:
                            raise RuntimeError(f'Schema mismatch while restoring {table}; apply matching migrations first')
                        names = list(row)
                        values = [json.dumps(row[n]) if isinstance(row[n], (dict, list)) else row[n] for n in names]
                        conn.execute(f'INSERT INTO {table} ({",".join(names)}) VALUES ({",".join("?" for _ in names)})', values)
                    fetched += len(rows)
                    if table == 'prediction_inputs':
                        last_prediction_id = int(rows[-1]['prediction_id'])
                        if len(rows) == page_size:
                            use_cursor = True
                    if not use_cursor:
                        offset += len(rows)
                counts[table] = fetched
            if not counts['competitions'] and not bootstrap:
                raise RuntimeError('Remote state empty; explicit --bootstrap required for first run')
            if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise RuntimeError('Remote snapshot has broken foreign keys; original state kept')
            # Restoring baseline rows must not queue deletions produced by initial schema seeds.
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_tombstones'").fetchone():
                conn.execute('DELETE FROM sync_tombstones')
            conn.commit()
            conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            conn.execute('PRAGMA journal_mode=DELETE')
            if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Restored database failed integrity check')
        if replace and target.exists():
            with closing(sqlite3.connect(stage)) as src_conn, closing(sqlite3.connect(target, timeout=30.0)) as dst_conn:
                dst_conn.execute('PRAGMA journal_mode=WAL')
                src_conn.backup(dst_conn)
                dst_conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        else:
            # Same-directory hard link publishes atomically and refuses an existing destination.
            os.link(stage, target)
        return counts
    finally:
        for suffix in ('', '-wal', '-shm'):
            Path(str(stage) + suffix).unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bootstrap', action='store_true', help='Allow a genuinely empty remote on initial setup')
    parser.add_argument('--replace', action='store_true', help='Atomically mirror remote state into an existing local SQLite DB')
    args = parser.parse_args()
    print(json.dumps(restore(bootstrap=args.bootstrap, replace=args.replace), sort_keys=True))
