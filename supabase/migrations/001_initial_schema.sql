-- ============================================================
-- KickOdds — PostgreSQL / Supabase Schema (PRD v2.0 §11.2)
-- Public read-only via RLS; writes exclusively via service_role
-- ============================================================

CREATE TABLE IF NOT EXISTS competitions (
  id SERIAL PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,           -- UCL, UEL, UECL, EPL, BL1, FL1, SA, PD
  name TEXT NOT NULL,
  country TEXT NOT NULL,
  flag_code TEXT NOT NULL,             -- gb-eng, de, fr, it, es, eu
  espn_slug TEXT NOT NULL,
  is_knockout_capable BOOLEAN NOT NULL DEFAULT FALSE,
  sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS teams (
  id TEXT PRIMARY KEY,                 -- Canonical id (e.g. espn_359)
  name TEXT NOT NULL,
  short_name TEXT NOT NULL,
  abbreviation TEXT NOT NULL,          -- 2-3 letters for copyright-free SVG badge
  country TEXT,
  color_primary TEXT NOT NULL DEFAULT '#1E40AF',
  color_secondary TEXT NOT NULL DEFAULT '#FFFFFF',
  elo_rating DOUBLE PRECISION NOT NULL DEFAULT 1500.0,
  attack_strength DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  defense_strength DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  ext_ids JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS matches (
  id TEXT PRIMARY KEY,                 -- Canonical match id (e.g. espn_401879225)
  competition_code TEXT NOT NULL REFERENCES competitions(code),
  season TEXT NOT NULL,
  matchday TEXT,
  stage TEXT,
  home_id TEXT NOT NULL REFERENCES teams(id),
  away_id TEXT NOT NULL REFERENCES teams(id),
  kickoff_utc TIMESTAMPTZ NOT NULL,
  venue TEXT,
  city TEXT,
  referee TEXT,
  status TEXT NOT NULL DEFAULT 'SCHEDULED', -- SCHEDULED, LINEUP_READY, LIVE, FINISHED, POSTPONED
  home_score INTEGER,
  away_score INTEGER,
  leg INTEGER,                         -- 1 or 2 for knockout legs
  agg_home INTEGER,
  agg_away INTEGER,
  ext_ids JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_matches_kickoff ON matches (kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_comp_kickoff ON matches (competition_code, kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_status ON matches (status);

CREATE TABLE IF NOT EXISTS standings (
  id SERIAL PRIMARY KEY,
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
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (competition_code, season, team_id)
);

CREATE TABLE IF NOT EXISTS team_form (
  id SERIAL PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id),
  match_ref TEXT NOT NULL,
  match_date TIMESTAMPTZ NOT NULL,
  opponent_name TEXT NOT NULL,
  opponent_abbr TEXT,
  competition_name TEXT,
  is_home BOOLEAN NOT NULL,
  gf INTEGER NOT NULL,
  ga INTEGER NOT NULL,
  xg_for DOUBLE PRECISION,
  xg_against DOUBLE PRECISION,
  result TEXT NOT NULL CHECK (result IN ('W', 'D', 'L')),
  UNIQUE (team_id, match_ref)
);

CREATE INDEX IF NOT EXISTS idx_team_form_team_date ON team_form (team_id, match_date DESC);

CREATE TABLE IF NOT EXISTS head_to_head (
  id SERIAL PRIMARY KEY,
  match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
  past_date TIMESTAMPTZ NOT NULL,
  competition_name TEXT,
  home_team TEXT NOT NULL,
  away_team TEXT NOT NULL,
  home_score INTEGER NOT NULL,
  away_score INTEGER NOT NULL,
  UNIQUE (match_id, past_date, home_team, away_team)
);

CREATE TABLE IF NOT EXISTS availability (
  id SERIAL PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id),
  player_name TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('injury', 'suspension', 'doubtful')),
  detail TEXT,
  importance TEXT NOT NULL DEFAULT 'rotation' CHECK (importance IN ('key', 'starter', 'rotation')),
  source TEXT NOT NULL,
  source_url TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (team_id, player_name)
);

CREATE TABLE IF NOT EXISTS lineups (
  id SERIAL PRIMARY KEY,
  match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
  team_id TEXT NOT NULL REFERENCES teams(id),
  formation TEXT,
  players JSONB NOT NULL DEFAULT '[]'::jsonb,
  is_official BOOLEAN NOT NULL DEFAULT FALSE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (match_id, team_id)
);

CREATE TABLE IF NOT EXISTS news (
  id SERIAL PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  domain TEXT NOT NULL,
  source_name TEXT NOT NULL,
  title TEXT NOT NULL,
  summary TEXT,
  published_at TIMESTAMPTZ NOT NULL,
  team_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
  competition_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
  is_hidden BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_news_published ON news (published_at DESC);

CREATE TABLE IF NOT EXISTS predictions (
  id SERIAL PRIMARY KEY,
  match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
  version TEXT NOT NULL CHECK (version IN ('H2', 'H1', 'LINEUP')),
  p_home INTEGER NOT NULL,
  p_draw INTEGER NOT NULL,
  p_away INTEGER NOT NULL,
  lambda_home DOUBLE PRECISION NOT NULL,
  lambda_away DOUBLE PRECISION NOT NULL,
  top_scores JSONB NOT NULL DEFAULT '[]'::jsonb,  -- [{score, prob}, ...]
  ko_prob_home INTEGER,                          -- Knockout progression % if 2nd leg
  ko_prob_away INTEGER,
  confidence TEXT NOT NULL CHECK (confidence IN ('Tinggi', 'Sedang', 'Rendah')),
  conclusion TEXT NOT NULL,
  model_source TEXT NOT NULL DEFAULT 'dixon-coles+nlp',
  is_latest BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (p_home + p_draw + p_away = 100),
  UNIQUE (match_id, version)
);

CREATE INDEX IF NOT EXISTS idx_predictions_match_latest ON predictions (match_id, is_latest);

CREATE TABLE IF NOT EXISTS prediction_factors (
  id SERIAL PRIMARY KEY,
  prediction_id INTEGER NOT NULL REFERENCES predictions(id) ON DELETE CASCADE,
  team TEXT NOT NULL CHECK (team IN ('home', 'away', 'both')),
  direction TEXT NOT NULL CHECK (direction IN ('up', 'down', 'neutral')),
  category TEXT NOT NULL,
  summary TEXT NOT NULL,
  impact TEXT NOT NULL CHECK (impact IN ('kecil', 'sedang', 'besar')),
  delta_pct DOUBLE PRECISION DEFAULT 0.0,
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
  correct_1x2 BOOLEAN NOT NULL,
  correct_score BOOLEAN NOT NULL,
  brier DOUBLE PRECISION NOT NULL,
  log_loss DOUBLE PRECISION NOT NULL,
  evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS backtest_results (
  id SERIAL PRIMARY KEY,
  competition_code TEXT NOT NULL,
  season TEXT NOT NULL,
  total_matches INTEGER NOT NULL,
  accuracy_1x2 DOUBLE PRECISION NOT NULL,
  accuracy_score DOUBLE PRECISION NOT NULL,
  brier_score DOUBLE PRECISION NOT NULL,
  log_loss DOUBLE PRECISION NOT NULL,
  calibration JSONB NOT NULL DEFAULT '[]'::jsonb,
  computed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (competition_code, season)
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
  id SERIAL PRIMARY KEY,
  job_name TEXT NOT NULL,
  status TEXT NOT NULL,
  details TEXT,
  ran_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Row Level Security (RLS): Public READ-ONLY, Worker writes via service_role
-- ============================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY[
    'competitions', 'teams', 'matches', 'standings', 'team_form',
    'head_to_head', 'availability', 'lineups', 'news',
    'predictions', 'prediction_factors', 'evaluations',
    'backtest_results', 'pipeline_runs'
  ]
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
    EXECUTE format('DROP POLICY IF EXISTS "public_read_%s" ON %I;', tbl, tbl);
    EXECUTE format('CREATE POLICY "public_read_%s" ON %I FOR SELECT TO anon, authenticated USING (true);', tbl, tbl);
  END LOOP;
END $$;
