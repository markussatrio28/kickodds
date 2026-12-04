"""Offline, read-only replay and chronological validation. Never imports config."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from model.replay_archive import load_artifact, matches_prediction, replay_artifact, validate_snapshots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path, help='Explicit local SQLite copy; opened mode=ro')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prediction-id', type=int)
    mode.add_argument('--split', help='UTC-offset timestamp: kickoffs before split train; others hold out')
    args = parser.parse_args()
    try:
        conn = sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        try:
            if args.prediction_id is not None:
                artifact = load_artifact(conn, args.prediction_id)
                report = replay_artifact(artifact) if artifact is not None else {'verified': False, 'reason': 'legacy_nonreplayable_or_missing'}
                prediction = conn.execute('SELECT * FROM predictions WHERE id=?', (args.prediction_id,)).fetchone()
                if report['verified'] and not matches_prediction(report['output'], prediction):
                    report.update(verified=False, reason='persisted_prediction_mismatch_or_missing')
                status = 0 if report['verified'] else 1
            else:
                report = validate_snapshots(conn, args.split)
                status = 0
        finally:
            conn.close()
    except (sqlite3.Error, ValueError, KeyError, TypeError, OverflowError) as exc:
        report, status = {'error': str(exc)}, 2
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return status


if __name__ == '__main__':
    raise SystemExit(main())
