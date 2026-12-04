"""Repairs create a new copy; the original remains the audit archive."""
from contextlib import closing
import hashlib
import importlib.util
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db import init_db


class RepairTests(unittest.TestCase):
    def test_repair_never_mutates_source_or_overwrites_output(self):
        self.assertIsNotNone(importlib.util.find_spec('repair_data'), 'No safe copy repair entrypoint')
        import repair_data
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp)/'original.db', Path(temp)/'corrected.db'
            init_db(source)
            with closing(sqlite3.connect(source)) as conn:
                for tid in ['h', 'a']:
                    conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES(?,?,?,?,?)", (tid,tid,tid,tid,'2026-01-01T00:00:00Z'))
                conn.execute("INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc,updated_at) VALUES('m','EPL','2026','h','a','2026-12-01T20:00:00Z','2026-12-01T00:00:00Z')")
                conn.execute("INSERT INTO head_to_head(match_id,past_date,home_team,away_team,home_score,away_score) VALUES('m','2026-12-01T15:00:00Z','h','a',1,1)")
                conn.execute("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('h','False entity','injury','RSS','2026-12-01T00:00:00Z')")
                conn.commit()
            original_hash = hashlib.sha256(source.read_bytes()).digest()
            plan = repair_data.inspect(source)
            self.assertEqual(plan['unsafe_h2h'], 1)
            self.assertEqual(plan['unverified_availability'], 1)
            repair_data.repair_copy(source, output)
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original_hash)
            with closing(sqlite3.connect(output)) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM head_to_head').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT count(*) FROM availability').fetchone()[0], 0)
            with self.assertRaises(FileExistsError):
                repair_data.repair_copy(source, output)
            with self.assertRaises(ValueError):
                repair_data.repair_copy(source, source)


if __name__ == '__main__':
    unittest.main()
