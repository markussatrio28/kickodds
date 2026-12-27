"""SQLite database layer (1:1 with Supabase Postgres schema) + optional Supabase sync."""

from __future__ import annotations

import hashlib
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


SYNC_DELETE_KEYS = {
    "team_form": ("team_id", "match_ref"),
    "head_to_head": ("match_id", "past_date", "home_team", "away_team"),
    "availability": ("team_id", "player_name"),
    "lineups": ("match_id", "team_id"),
    "standings": ("competition_code", "season", "team_id"),
    "backtest_results": ("competition_code", "season"),
    "evaluations": ("match_id",),
}
SQLITE_SCHEMA += """
CREATE TABLE IF NOT EXISTS sync_tombstones (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT NOT NULL,
  key_json TEXT NOT NULL
);
"""
for _table, _keys in SYNC_DELETE_KEYS.items():
    _args = ", ".join(f"'{key}', OLD.{key}" for key in _keys)
    SQLITE_SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS sync_delete_{_table} AFTER DELETE ON {_table}
BEGIN
  INSERT INTO sync_tombstones(table_name, key_json)
  VALUES ('{_table}', json_object({_args}));
END;
"""


def init_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SQLITE_SCHEMA)
        from model.replay_archive import init_archive_schema
        init_archive_schema(conn)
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
    client: Any = None,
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
    if client is None:
        with httpx.Client(timeout=30.0) as owned_client:
            return sync_table_to_supabase(table, rows, on_conflict, return_rep, batch_size, owned_client)

    for i in range(0, len(rows), batch_size):
        chunk = rows[i : i + batch_size]
        last_err: Exception | None = None
        for attempt in range(3):
            try:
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
    url, key = _get_sb_credentials()
    if not url or not key:
        raise RuntimeError("Supabase delete requires writer credentials")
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


def _sb_rpc(client: Any, name: str, payload: dict[str, Any]) -> Any:
    url, key = _get_sb_credentials()
    response = client.post(
        f"{_supabase_rest_base(url)}/rpc/{name}",
        headers=_supabase_headers(key, prefer="return=representation"), json=payload,
    )
    if response.status_code not in (200, 201, 204):
        raise RuntimeError(f"Supabase RPC {name} failed ({response.status_code}): {response.text[:300]}")
    return response.json() if response.content else None


def _validate_prediction_input(row, conn):
    if set(row.keys()) != {"prediction_id", "schema_version", "artifact", "sha256"}:
        raise ValueError("archive columns mismatch")
    pid, version, text, digest = (row[k] for k in ("prediction_id", "schema_version", "artifact", "sha256"))
    if type(pid) is not int or pid <= 0 or not conn.execute("SELECT 1 FROM predictions WHERE id=?", (pid,)).fetchone():
        raise ValueError("archive prediction ID missing or invalid")
    if type(version) is not int or version != 1 or not isinstance(text, str) or not isinstance(digest, str):
        raise ValueError("archive schema or text invalid")
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
        raise ValueError("archive checksum mismatch")
    def reject_constant(value):
        raise ValueError("archive JSON constant invalid")
    try:
        artifact = json.loads(text, parse_constant=reject_constant)
    except ValueError as exc:
        raise ValueError("archive JSON invalid") from exc
    if not isinstance(artifact, dict) or type(artifact.get("schema_version")) is not int or artifact["schema_version"] != version:
        raise ValueError("archive schema version mismatch")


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

    import httpx

    counts: dict[str, int] = {}
    with httpx.Client(timeout=30.0) as client, get_conn(db_path) as conn:
        if _sb_rpc(client, "sync_schema_version", {}) != 2:
            raise RuntimeError("Supabase sync schema version mismatch; apply prediction_input_sync migration first")
        from model.replay_archive import init_archive_schema
        init_archive_schema(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS sync_checkpoints (
            table_name TEXT NOT NULL, row_key TEXT NOT NULL, destination TEXT NOT NULL,
            content_hash TEXT NOT NULL, remote_id INTEGER,
            PRIMARY KEY (table_name, row_key))""")
        destination = _supabase_rest_base(url)
        checkpoints = {(r["table_name"], r["row_key"]): (r["content_hash"], r["remote_id"])
                       for r in conn.execute("SELECT * FROM sync_checkpoints WHERE destination=?", (destination,))}
        conn.execute("CREATE TABLE IF NOT EXISTS sync_inflight (id INTEGER PRIMARY KEY CHECK (id=1))")
        if conn.execute("SELECT 1 FROM sync_inflight").fetchone():
            checkpoints = {}
        # Crash/partial publication makes old hashes unsafe, including local edits reverted on retry.
        conn.execute("INSERT OR IGNORE INTO sync_inflight VALUES (1)")
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        archives = conn.execute("SELECT * FROM prediction_inputs ORDER BY prediction_id").fetchall()
        for row in archives:
            _validate_prediction_input(row, conn)
        pending = []
        tombstones = conn.execute("SELECT * FROM sync_tombstones ORDER BY id").fetchall()

        def encoded(value):
            return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

        def checkpoint(table, identity, payload, remote_id=None):
            row_key = encoded(identity)
            digest = hashlib.sha256(encoded(payload).encode("utf-8")).hexdigest()
            previous = checkpoints.get((table, row_key))
            pending.append((table, row_key, destination, digest, remote_id))
            return previous if previous and previous[0] == digest else None

        def sync_rows(table, rows, on_conflict, *, force=False):
            keys = on_conflict.split(",")
            deleted = [json.loads(t["key_json"]) for t in tombstones if t["table_name"] == table]
            deleted_keys = {encoded([item[k] for k in keys]) for item in deleted}
            changed = []
            for row in rows:
                identity = [row[k] for k in keys]
                previous = checkpoint(table, identity, row) if not force else None
                if not previous or encoded(identity) in deleted_keys:
                    changed.append(row)
            if table in SYNC_DELETE_KEYS:
                # Finish explicit deletes before upserts so later batches cannot erase reinserted rows.
                for i in range(0, len(deleted), 200):
                    _sb_rpc(client, "sync_scoped_rows", {
                        "table_name": table, "rows": [], "tombstones": deleted[i:i + 200],
                    })
                for i in range(0, len(changed), 200):
                    _sb_rpc(client, "sync_scoped_rows", {
                        "table_name": table, "rows": changed[i:i + 200], "tombstones": [],
                    })
            elif changed:
                sync_table_to_supabase(table, changed, on_conflict=on_conflict, client=client)
            return changed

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
        sync_rows("competitions", comps, on_conflict="code")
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
        sync_rows("teams", teams, on_conflict="id")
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
        changed_matches = {r["id"] for r in sync_rows("matches", matches, on_conflict="id")}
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
        sync_rows("standings", standings, on_conflict="competition_code,season,team_id")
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
        sync_rows("team_form", forms, on_conflict="team_id,match_ref")
        counts["team_form"] = len(forms)

        # 6. head_to_head (deduplicate SQLite TEXT dates that resolve to the same Postgres TIMESTAMPTZ)
        def _h2h_pg_instant(raw: str) -> str:
            from datetime import datetime, timezone
            import re

            s = str(raw or "").strip()
            if len(s) == 10:
                s = f"{s}T00:00:00+00:00"
            else:
                s = re.sub(
                    r"\.(\d{1,5})(?=[+-]\d{2}:\d{2}|Z|$)",
                    lambda m: "." + m.group(1).ljust(6, "0"),
                    s,
                ).replace("Z", "+00:00")
            try:
                dt = datetime.fromisoformat(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                return s

        h2h_by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for r in conn.execute("SELECT * FROM head_to_head").fetchall():
            canon_ts = _h2h_pg_instant(r["past_date"])
            key = (r["match_id"], canon_ts, r["home_team"], r["away_team"])
            cand = {
                "match_id": r["match_id"],
                "past_date": canon_ts,
                "competition_name": r["competition_name"],
                "home_team": r["home_team"],
                "away_team": r["away_team"],
                "home_score": r["home_score"],
                "away_score": r["away_score"],
            }
            if key not in h2h_by_key or len(str(r["past_date"])) > 10:
                h2h_by_key[key] = cand
        h2h = list(h2h_by_key.values())
        sync_rows("head_to_head", h2h, on_conflict="match_id,past_date,home_team,away_team")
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
        sync_rows("availability", avail, on_conflict="team_id,player_name")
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
        sync_rows("lineups", lineups, on_conflict="match_id,team_id")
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
        sync_rows("news", news_rows, on_conflict="url")
        counts["news"] = len(news_rows)

        # Snapshot IDs are database-local; never deduplicate different creation times.
        from datetime import datetime
        import re

        def snapshot_key(row):
            raw = re.sub(r"\.(\d{1,5})(?=[+-]\d{2}:\d{2}|Z|$)", lambda m: "." + m.group(1).ljust(6, "0"), row["created_at"].strip())
            return (row["match_id"], row["version"], datetime.fromisoformat(raw.replace("Z", "+00:00")))

        factors_by_prediction: dict[int, list[dict[str, Any]]] = {}
        for factor in conn.execute("SELECT * FROM prediction_factors ORDER BY id").fetchall():
            data = dict(factor)
            data.pop("id")
            pid = data.pop("prediction_id")
            factors_by_prediction.setdefault(pid, []).append(data)
        local_to_pg_pred: dict[int, int] = {}
        seen: dict[tuple, tuple[dict, list, int]] = {}
        for row in conn.execute("SELECT * FROM predictions ORDER BY created_at, id").fetchall():
            prediction = dict(row)
            local_id = prediction.pop("id")
            prediction.pop("is_latest")
            prediction["top_scores"] = _jparse(prediction["top_scores"], [])
            factors = factors_by_prediction.get(local_id, [])
            identity = snapshot_key(prediction)
            if identity in seen:
                previous, previous_factors, remote_id = seen[identity]
                if previous != prediction or previous_factors != factors:
                    raise RuntimeError("Conflicting local immutable snapshot key")
            else:
                payload = {"prediction": prediction, "factors": factors}
                previous = checkpoint("predictions", [*identity[:2], identity[2].isoformat()], payload)
                # RPC also recomputes latest after fixture correction.
                if previous and prediction["match_id"] not in changed_matches:
                    remote_id = previous[1]
                else:
                    remote = _sb_rpc(client, "sync_prediction_snapshot", payload)
                    if not isinstance(remote, list) or len(remote) != 1 or snapshot_key(remote[0]) != identity:
                        raise RuntimeError("Supabase snapshot ID mapping missing or mismatched")
                    remote_id = remote[0].get("id")
                if type(remote_id) is not int or remote_id <= 0:
                    raise RuntimeError("Supabase snapshot ID mapping invalid")
                pending[-1] = (*pending[-1][:-1], remote_id)
                seen[identity] = (prediction, factors, remote_id)
            local_to_pg_pred[local_id] = remote_id
        counts["predictions"] = len(seen)
        counts["prediction_factors"] = sum(len(value[1]) for value in seen.values())

        for row in archives:
            payload = dict(row)
            remote_id = local_to_pg_pred.get(payload["prediction_id"])
            if not remote_id:
                raise RuntimeError("Archive snapshot ID mapping missing")
            payload["prediction_id"] = remote_id
            previous = checkpoint("prediction_inputs", [row["prediction_id"]], payload, remote_id)
            if not previous or previous[1] != remote_id:
                _sb_rpc(client, "sync_prediction_input", payload)
        counts["prediction_inputs"] = len(archives)

        # 12. evaluations
        evals_payload = []
        for r in conn.execute("SELECT * FROM evaluations").fetchall():
            pg_pid = local_to_pg_pred.get(int(r["prediction_id"]))
            if not pg_pid:
                raise RuntimeError("Evaluation snapshot ID mapping missing")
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
        sync_rows("evaluations", evals_payload, on_conflict="match_id")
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
        sync_rows("backtest_results", bt_payload, on_conflict="competition_code,season")
        counts["backtest_results"] = len(bt_payload)

        # Publish actual latest job states; sync success alone is not pipeline readiness.
        jobs = [dict(r) for r in conn.execute("""SELECT job_name,status,details,ran_at FROM pipeline_runs p
            WHERE p.id=(SELECT p2.id FROM pipeline_runs p2 WHERE p2.job_name=p.job_name
                ORDER BY julianday(p2.ran_at) DESC,p2.id DESC LIMIT 1)
            AND p.job_name != 'sync_supabase'""").fetchall()]
        sync_rows("pipeline_runs", jobs, on_conflict="job_name,ran_at")

        # 14. Publish sync completion only after all preceding writes succeed.
        sync_rows(
            "pipeline_runs",
            [
                {
                    "job_name": "sync_supabase",
                    "status": "OK",
                    "details": json.dumps(counts),
                    "ran_at": utc_now().isoformat(),
                }
            ],
            on_conflict="job_name,ran_at", force=True,
        )

        conn.execute("DELETE FROM sync_checkpoints")
        conn.executemany("INSERT INTO sync_checkpoints VALUES (?,?,?,?,?)", pending)
        conn.execute("DELETE FROM sync_inflight")
        conn.executemany("DELETE FROM sync_tombstones WHERE id = ?", [(t["id"],) for t in tombstones])

    print(f"[supabase] Synced cleanly: {counts}")
    return counts


if __name__ == "__main__":
    import sys

    if "--sync-supabase" in sys.argv:
        sync_all_to_supabase()

