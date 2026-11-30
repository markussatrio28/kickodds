"""SQLite database layer (1:1 with Supabase Postgres schema) + optional Supabase sync."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from config import COMPETITIONS, DB_PATH, utc_now

SQLITE_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS competitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  country TEXT NOT NULL,
  flag_code TEXT NOT NULL,
  espn_slug TEXT NOT NULL,
  is_knockout_capable INTEGER NOT NULL DEFAULT 0,
  sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS teams (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  short_name TEXT NOT NULL,
  abbreviation TEXT NOT NULL,
  country TEXT,
  color_primary TEXT NOT NULL DEFAULT '#1E40AF',
  color_secondary TEXT NOT NULL DEFAULT '#FFFFFF',
  elo_rating REAL NOT NULL DEFAULT 1500.0,
  attack_strength REAL NOT NULL DEFAULT 0.0,
  defense_strength REAL NOT NULL DEFAULT 0.0,
  ext_ids TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS matches (
  id TEXT PRIMARY KEY,
  competition_code TEXT NOT NULL REFERENCES competitions(code),
  season TEXT NOT NULL,
  matchday TEXT,
  stage TEXT,
  home_id TEXT NOT NULL REFERENCES teams(id),
  away_id TEXT NOT NULL REFERENCES teams(id),
  kickoff_utc TEXT NOT NULL,
  venue TEXT,
  city TEXT,
  referee TEXT,
  status TEXT NOT NULL DEFAULT 'SCHEDULED',
  home_score INTEGER,
  away_score INTEGER,
  leg INTEGER,
  agg_home INTEGER,
  agg_away INTEGER,
  ext_ids TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_matches_kickoff ON matches (kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_comp_kickoff ON matches (competition_code, kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_status ON matches (status);

CREATE TABLE IF NOT EXISTS standings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  competition_code TEXT NOT NULL REFERENCES competitions(code),
  season TEXT NOT NULL,
  team_id TEXT NOT NULL REFERENCES teams(id),
  rank INTEGER NOT NULL,
  played INTEGER NOT NULL DEFAULT 0,
  won INTEGER NOT NULL DEFAULT 0,
  drawn INTEGER NOT NULL DEFAULT 0,
  lost INTEGER NOT NULL DEFAULT 0,
  gf INTEGER NOT NULL DEFAULT 0,
  ga INTEGER NOT NULL DEFAULT 0,
  gd INTEGER NOT NULL DEFAULT 0,
  points INTEGER NOT NULL DEFAULT 0,
  form TEXT,
  note TEXT,
  updated_at TEXT NOT NULL,
  UNIQUE (competition_code, season, team_id)
);

CREATE TABLE IF NOT EXISTS team_form (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  team_id TEXT NOT NULL REFERENCES teams(id),
  match_ref TEXT NOT NULL,
  match_date TEXT NOT NULL,
  opponent_name TEXT NOT NULL,
  opponent_abbr TEXT,
  competition_name TEXT,
  is_home INTEGER NOT NULL,
  gf INTEGER NOT NULL,
  ga INTEGER NOT NULL,
  xg_for REAL,
  xg_against REAL,
  result TEXT NOT NULL CHECK (result IN ('W', 'D', 'L')),
  UNIQUE (team_id, match_ref)
);

CREATE INDEX IF NOT EXISTS idx_team_form_team_date ON team_form (team_id, match_date DESC);

CREATE TABLE IF NOT EXISTS head_to_head (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
  past_date TEXT NOT NULL,
  competition_name TEXT,
  home_team TEXT NOT NULL,
  away_team TEXT NOT NULL,
  home_score INTEGER NOT NULL,
  away_score INTEGER NOT NULL,
  UNIQUE (match_id, past_date, home_team, away_team)
);

CREATE TABLE IF NOT EXISTS availability (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  team_id TEXT NOT NULL REFERENCES teams(id),
  player_name TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('injury', 'suspension', 'doubtful')),
  detail TEXT,
  importance TEXT NOT NULL DEFAULT 'rotation' CHECK (importance IN ('key', 'starter', 'rotation')),
  source TEXT NOT NULL,
  source_url TEXT,
  updated_at TEXT NOT NULL,
  UNIQUE (team_id, player_name)
);

CREATE TABLE IF NOT EXISTS lineups (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
  team_id TEXT NOT NULL REFERENCES teams(id),
  formation TEXT,
  players TEXT NOT NULL DEFAULT '[]',
  is_official INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  UNIQUE (match_id, team_id)
);

CREATE TABLE IF NOT EXISTS news (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT UNIQUE NOT NULL,
  domain TEXT NOT NULL,
  source_name TEXT NOT NULL,
  title TEXT NOT NULL,
  summary TEXT,
  published_at TEXT NOT NULL,
  team_ids TEXT NOT NULL DEFAULT '[]',
  competition_codes TEXT NOT NULL DEFAULT '[]',
  is_hidden INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_news_published ON news (published_at DESC);

CREATE TABLE IF NOT EXISTS predictions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
  version TEXT NOT NULL CHECK (version IN ('H2', 'H1', 'LINEUP')),
  p_home INTEGER NOT NULL,
  p_draw INTEGER NOT NULL,
  p_away INTEGER NOT NULL,
  lambda_home REAL NOT NULL,
  lambda_away REAL NOT NULL,
  top_scores TEXT NOT NULL DEFAULT '[]',
  ko_prob_home INTEGER,
  ko_prob_away INTEGER,
  confidence TEXT NOT NULL CHECK (confidence IN ('Tinggi', 'Sedang', 'Rendah')),
  conclusion TEXT NOT NULL,
  model_source TEXT NOT NULL DEFAULT 'dixon-coles+nlp',
  is_latest INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  CHECK (p_home + p_draw + p_away = 100)
);

CREATE INDEX IF NOT EXISTS idx_predictions_match_latest ON predictions (match_id, is_latest);

CREATE TABLE IF NOT EXISTS prediction_factors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  prediction_id INTEGER NOT NULL REFERENCES predictions(id) ON DELETE CASCADE,
  team TEXT NOT NULL CHECK (team IN ('home', 'away', 'both')),
  direction TEXT NOT NULL CHECK (direction IN ('up', 'down', 'neutral')),
  category TEXT NOT NULL,
  summary TEXT NOT NULL,
  impact TEXT NOT NULL CHECK (impact IN ('kecil', 'sedang', 'besar')),
  delta_pct REAL DEFAULT 0.0,
  source_name TEXT NOT NULL,
  source_url TEXT,
  source_date TEXT
);

CREATE TABLE IF NOT EXISTS evaluations (
  match_id TEXT PRIMARY KEY REFERENCES matches(id) ON DELETE CASCADE,
  prediction_id INTEGER NOT NULL REFERENCES predictions(id),
  competition_code TEXT NOT NULL,
  actual_result TEXT NOT NULL CHECK (actual_result IN ('H', 'D', 'A')),
  predicted_result TEXT NOT NULL CHECK (predicted_result IN ('H', 'D', 'A')),
  actual_score TEXT NOT NULL,
  predicted_score TEXT NOT NULL,
  correct_1x2 INTEGER NOT NULL,
  correct_score INTEGER NOT NULL,
  brier REAL NOT NULL,
  log_loss REAL NOT NULL,
  evaluated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backtest_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  competition_code TEXT NOT NULL,
  season TEXT NOT NULL,
  total_matches INTEGER NOT NULL,
  accuracy_1x2 REAL NOT NULL,
  accuracy_score REAL NOT NULL,
  brier_score REAL NOT NULL,
  log_loss REAL NOT NULL,
  calibration TEXT NOT NULL DEFAULT '[]',
  computed_at TEXT NOT NULL,
  UNIQUE (competition_code, season)
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_name TEXT NOT NULL,
  status TEXT NOT NULL,
  details TEXT,
  ran_at TEXT NOT NULL
);
"""


def init_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SQLITE_SCHEMA)
        for comp in COMPETITIONS:
            conn.execute(
                """
                INSERT INTO competitions (code, name, country, flag_code, espn_slug, is_knockout_capable, sort_order)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                  name=excluded.name,
                  country=excluded.country,
                  flag_code=excluded.flag_code,
                  espn_slug=excluded.espn_slug,
                  is_knockout_capable=excluded.is_knockout_capable,
                  sort_order=excluded.sort_order
                """,
                (
                    comp["code"],
                    comp["name"],
                    comp["country"],
                    comp["flag_code"],
                    comp["espn_slug"],
                    1 if comp["is_knockout_capable"] else 0,
                    comp["sort_order"],
                ),
            )
        conn.commit()
    finally:
        conn.close()


@contextmanager
def get_conn(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    if not db_path.exists():
        init_db(db_path)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def log_pipeline_run(conn: sqlite3.Connection, job_name: str, status: str, details: str = "") -> None:
    conn.execute(
        "INSERT INTO pipeline_runs (job_name, status, details, ran_at) VALUES (?, ?, ?, ?)",
        (job_name, status, details, utc_now().isoformat()),
    )


def upsert_team(conn: sqlite3.Connection, team: dict[str, Any]) -> None:
    now = utc_now().isoformat()
    conn.execute(
        """
        INSERT INTO teams (id, name, short_name, abbreviation, country, color_primary, color_secondary, ext_ids, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          short_name=excluded.short_name,
          abbreviation=excluded.abbreviation,
          country=COALESCE(excluded.country, teams.country),
          color_primary=CASE WHEN excluded.color_primary != '#1E40AF' THEN excluded.color_primary ELSE teams.color_primary END,
          color_secondary=CASE WHEN excluded.color_secondary != '#FFFFFF' THEN excluded.color_secondary ELSE teams.color_secondary END,
          ext_ids=excluded.ext_ids,
          updated_at=excluded.updated_at
        """,
        (
            team["id"],
            team["name"],
            team.get("short_name") or team["name"],
            (team.get("abbreviation") or team["name"][:3]).upper()[:3],
            team.get("country"),
            team.get("color_primary") or "#1E40AF",
            team.get("color_secondary") or "#FFFFFF",
            json.dumps(team.get("ext_ids") or {}),
            now,
        ),
    )


def _supabase_headers(key: str, prefer: str = "resolution=merge-duplicates,return=minimal") -> dict[str, str]:
    headers = {
        "apikey": key,
        "Content-Type": "application/json",
        "Prefer": prefer,
    }
    # Legacy JWT keys (eyJ...) require Bearer auth; new sb_secret_/sb_publishable_ keys must ONLY use apikey
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _supabase_rest_base(url: str) -> str:
    u = url.strip().rstrip("/")
    return u if u.endswith("/rest/v1") else f"{u}/rest/v1"


def _get_sb_credentials() -> tuple[str, str]:
    url = (os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL") or "").strip()
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_SECRET_KEY")
        or os.environ.get("SUPABASE_KEY")
        or ""
    ).strip()
    return url, key


def sync_table_to_supabase(
    table: str,
    rows: list[dict[str, Any]],
    on_conflict: str | None = None,
    return_rep: bool = False,
    batch_size: int = 200,
) -> list[dict[str, Any]]:
    """Upsert rows to Supabase PostgREST in batches (supports sb_secret_* and legacy JWT keys)."""
    url, key = _get_sb_credentials()
    if not url or not key or not rows:
        return []
    import time
    import httpx

    endpoint = f"{_supabase_rest_base(url)}/{table}"
    if on_conflict:
        endpoint += f"?on_conflict={on_conflict}"
    prefer = (
        "resolution=merge-duplicates,return=representation"
        if return_rep
        else "resolution=merge-duplicates,return=minimal"
    )
    headers = _supabase_headers(key, prefer=prefer)
    returned: list[dict[str, Any]] = []

    for i in range(0, len(rows), batch_size):
        chunk = rows[i : i + batch_size]
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                with httpx.Client(timeout=30.0) as client:
                    r = client.post(endpoint, headers=headers, json=chunk)
                if r.status_code not in (200, 201, 204):
                    raise RuntimeError(f"Supabase upsert failed on '{table}' ({r.status_code}): {r.text[:300]}")
                if return_rep and r.text:
                    data = r.json()
                    if isinstance(data, list):
                        returned.extend(data)
                last_err = None
                break
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_err = exc
                time.sleep(1.5 * (attempt + 1))
        if last_err is not None:
            raise last_err
    return returned


def _sb_delete(table: str, query: str) -> None:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        return
    import time
    import httpx

    headers = _supabase_headers(key, prefer="return=minimal")
    for attempt in range(3):
        try:
            r = httpx.delete(f"{_supabase_rest_base(url)}/{table}?{query}", headers=headers, timeout=30.0)
            if r.status_code not in (200, 204):
                raise RuntimeError(f"Supabase delete failed on '{table}' ({r.status_code}): {r.text[:300]}")
            return
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError):
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))


def _jparse(raw: Any, fallback: Any) -> Any:
    if not isinstance(raw, str):
        return fallback if raw is None else raw
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def sync_all_to_supabase(db_path: Path = DB_PATH) -> dict[str, int]:
    """Sync all local SQLite tables to Supabase PostgreSQL in foreign-key order (idempotent)."""
    url, key = _get_sb_credentials()
    if not url or not key:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise RuntimeError(
                "Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY in GitHub Actions Secrets! "
                "Add both in Repo -> Settings -> Secrets and variables -> Actions."
            )
        print("[supabase] Skipped sync (SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY not set)")
        return {}

    counts: dict[str, int] = {}
    with get_conn(db_path) as conn:
        # 1. competitions
        comps = [
            {
                "code": r["code"],
                "name": r["name"],
                "country": r["country"],
                "flag_code": r["flag_code"],
                "espn_slug": r["espn_slug"],
                "is_knockout_capable": bool(r["is_knockout_capable"]),
                "sort_order": r["sort_order"],
            }
            for r in conn.execute("SELECT * FROM competitions").fetchall()
        ]
        sync_table_to_supabase("competitions", comps, on_conflict="code")
        counts["competitions"] = len(comps)

        # 2. teams
        teams = [
            {
                "id": r["id"],
                "name": r["name"],
                "short_name": r["short_name"],
                "abbreviation": r["abbreviation"],
                "country": r["country"],
                "color_primary": r["color_primary"],
                "color_secondary": r["color_secondary"],
                "elo_rating": r["elo_rating"],
                "attack_strength": r["attack_strength"],
                "defense_strength": r["defense_strength"],
                "ext_ids": _jparse(r["ext_ids"], {}),
                "updated_at": r["updated_at"],
            }
            for r in conn.execute("SELECT * FROM teams").fetchall()
        ]
        sync_table_to_supabase("teams", teams, on_conflict="id")
        counts["teams"] = len(teams)

        # 3. matches
        matches = [
            {
                "id": r["id"],
                "competition_code": r["competition_code"],
                "season": r["season"],
                "matchday": r["matchday"],
                "stage": r["stage"],
                "home_id": r["home_id"],
                "away_id": r["away_id"],
                "kickoff_utc": r["kickoff_utc"],
                "venue": r["venue"],
                "city": r["city"],
                "referee": r["referee"],
                "status": r["status"],
                "home_score": r["home_score"],
                "away_score": r["away_score"],
                "leg": r["leg"],
                "agg_home": r["agg_home"],
                "agg_away": r["agg_away"],
                "ext_ids": _jparse(r["ext_ids"], {}),
                "updated_at": r["updated_at"],
            }
            for r in conn.execute("SELECT * FROM matches").fetchall()
        ]
        sync_table_to_supabase("matches", matches, on_conflict="id")
        counts["matches"] = len(matches)

        # 4. standings
        standings = [
            {
                "competition_code": r["competition_code"],
                "season": r["season"],
                "team_id": r["team_id"],
                "rank": r["rank"],
                "played": r["played"],
                "won": r["won"],
                "drawn": r["drawn"],
                "lost": r["lost"],
                "gf": r["gf"],
                "ga": r["ga"],
                "gd": r["gd"],
                "points": r["points"],
                "form": r["form"],
                "note": r["note"],
                "updated_at": r["updated_at"],
            }
            for r in conn.execute("SELECT * FROM standings").fetchall()
        ]
        sync_table_to_supabase("standings", standings, on_conflict="competition_code,season,team_id")
        counts["standings"] = len(standings)

        # 5. team_form
        forms = [
            {
                "team_id": r["team_id"],
                "match_ref": r["match_ref"],
                "match_date": r["match_date"],
                "opponent_name": r["opponent_name"],
                "opponent_abbr": r["opponent_abbr"],
                "competition_name": r["competition_name"],
                "is_home": bool(r["is_home"]),
                "gf": r["gf"],
                "ga": r["ga"],
                "xg_for": r["xg_for"],
                "xg_against": r["xg_against"],
                "result": r["result"],
            }
            for r in conn.execute("SELECT * FROM team_form").fetchall()
        ]
        sync_table_to_supabase("team_form", forms, on_conflict="team_id,match_ref")
        counts["team_form"] = len(forms)

        # 6. head_to_head
        h2h = [
            {
                "match_id": r["match_id"],
                "past_date": r["past_date"],
                "competition_name": r["competition_name"],
                "home_team": r["home_team"],
                "away_team": r["away_team"],
                "home_score": r["home_score"],
                "away_score": r["away_score"],
            }
            for r in conn.execute("SELECT * FROM head_to_head").fetchall()
        ]
        sync_table_to_supabase("head_to_head", h2h, on_conflict="match_id,past_date,home_team,away_team")
        counts["head_to_head"] = len(h2h)

        # 7. availability
        avail = [
            {
                "team_id": r["team_id"],
                "player_name": r["player_name"],
                "type": r["type"],
                "detail": r["detail"],
                "importance": r["importance"],
                "source": r["source"],
                "source_url": r["source_url"],
                "updated_at": r["updated_at"],
            }
            for r in conn.execute("SELECT * FROM availability").fetchall()
        ]
        sync_table_to_supabase("availability", avail, on_conflict="team_id,player_name")
        counts["availability"] = len(avail)

        # 8. lineups
        lineups = [
            {
                "match_id": r["match_id"],
                "team_id": r["team_id"],
                "formation": r["formation"],
                "players": _jparse(r["players"], []),
                "is_official": bool(r["is_official"]),
                "updated_at": r["updated_at"],
            }
            for r in conn.execute("SELECT * FROM lineups").fetchall()
        ]
        sync_table_to_supabase("lineups", lineups, on_conflict="match_id,team_id")
        counts["lineups"] = len(lineups)

        # 9. news
        news_rows = [
            {
                "url": r["url"],
                "domain": r["domain"],
                "source_name": r["source_name"],
                "title": r["title"],
                "summary": r["summary"],
                "published_at": r["published_at"],
                "team_ids": _jparse(r["team_ids"], []),
                "competition_codes": _jparse(r["competition_codes"], []),
                "is_hidden": bool(r["is_hidden"]),
            }
            for r in conn.execute("SELECT * FROM news").fetchall()
        ]
        sync_table_to_supabase("news", news_rows, on_conflict="url")
        counts["news"] = len(news_rows)

        # 10. predictions (deduped by match_id + version; returns Postgres IDs)
        local_preds = conn.execute(
            "SELECT * FROM predictions ORDER BY created_at ASC"
        ).fetchall()
        # Keep newest local row per (match_id, version)
        dedup_preds: dict[tuple[str, str], sqlite3.Row] = {}
        for r in local_preds:
            dedup_preds[(r["match_id"], r["version"])] = r
        pred_payload = [
            {
                "match_id": r["match_id"],
                "version": r["version"],
                "p_home": r["p_home"],
                "p_draw": r["p_draw"],
                "p_away": r["p_away"],
                "lambda_home": r["lambda_home"],
                "lambda_away": r["lambda_away"],
                "top_scores": _jparse(r["top_scores"], []),
                "ko_prob_home": r["ko_prob_home"],
                "ko_prob_away": r["ko_prob_away"],
                "confidence": r["confidence"],
                "conclusion": r["conclusion"],
                "model_source": r["model_source"],
                "is_latest": bool(r["is_latest"]),
                "created_at": r["created_at"],
            }
            for r in dedup_preds.values()
        ]
        pg_preds = sync_table_to_supabase(
            "predictions", pred_payload, on_conflict="match_id,version", return_rep=True
        )
        counts["predictions"] = len(pg_preds)

        # Map local prediction id -> remote Postgres prediction id
        pg_id_by_key = {(p["match_id"], p["version"]): p["id"] for p in pg_preds}
        local_to_pg_pred: dict[int, int] = {}
        for (mid, ver), r in dedup_preds.items():
            if (mid, ver) in pg_id_by_key:
                local_to_pg_pred[int(r["id"])] = int(pg_id_by_key[(mid, ver)])

        # 11. prediction_factors (replace cleanly for synced predictions)
        if local_to_pg_pred:
            pg_ids = list(set(local_to_pg_pred.values()))
            for i in range(0, len(pg_ids), 100):
                chunk_ids = ",".join(str(x) for x in pg_ids[i : i + 100])
                _sb_delete("prediction_factors", f"prediction_id=in.({chunk_ids})")

            fac_payload = []
            for local_pid, pg_pid in local_to_pg_pred.items():
                frows = conn.execute(
                    "SELECT * FROM prediction_factors WHERE prediction_id = ? ORDER BY id ASC",
                    (local_pid,),
                ).fetchall()
                for f in frows:
                    fac_payload.append(
                        {
                            "prediction_id": pg_pid,
                            "team": f["team"],
                            "direction": f["direction"],
                            "category": f["category"],
                            "summary": f["summary"],
                            "impact": f["impact"],
                            "delta_pct": f["delta_pct"],
                            "source_name": f["source_name"],
                            "source_url": f["source_url"],
                            "source_date": f["source_date"],
                        }
                    )
            sync_table_to_supabase("prediction_factors", fac_payload)
            counts["prediction_factors"] = len(fac_payload)

        # 12. evaluations
        evals_payload = []
        for r in conn.execute("SELECT * FROM evaluations").fetchall():
            pg_pid = local_to_pg_pred.get(int(r["prediction_id"]))
            if not pg_pid:
                continue
            evals_payload.append(
                {
                    "match_id": r["match_id"],
                    "prediction_id": pg_pid,
                    "competition_code": r["competition_code"],
                    "actual_result": r["actual_result"],
                    "predicted_result": r["predicted_result"],
                    "actual_score": r["actual_score"],
                    "predicted_score": r["predicted_score"],
                    "correct_1x2": bool(r["correct_1x2"]),
                    "correct_score": bool(r["correct_score"]),
                    "brier": r["brier"],
                    "log_loss": r["log_loss"],
                    "evaluated_at": r["evaluated_at"],
                }
            )
        sync_table_to_supabase("evaluations", evals_payload, on_conflict="match_id")
        counts["evaluations"] = len(evals_payload)

        # 13. backtest_results
        bt_payload = [
            {
                "competition_code": r["competition_code"],
                "season": r["season"],
                "total_matches": r["total_matches"],
                "accuracy_1x2": r["accuracy_1x2"],
                "accuracy_score": r["accuracy_score"],
                "brier_score": r["brier_score"],
                "log_loss": r["log_loss"],
                "calibration": _jparse(r["calibration"], []),
                "computed_at": r["computed_at"],
            }
            for r in conn.execute("SELECT * FROM backtest_results").fetchall()
        ]
        sync_table_to_supabase("backtest_results", bt_payload, on_conflict="competition_code,season")
        counts["backtest_results"] = len(bt_payload)

        # 14. latest pipeline_runs entry (also keeps Supabase Free active!)
        sync_table_to_supabase(
            "pipeline_runs",
            [
                {
                    "job_name": "sync_supabase",
                    "status": "OK",
                    "details": json.dumps(counts),
                    "ran_at": utc_now().isoformat(),
                }
            ],
        )

    print(f"[supabase] Synced cleanly: {counts}")
    return counts


if __name__ == "__main__":
    import sys

    if "--sync-supabase" in sys.argv:
        sync_all_to_supabase()

