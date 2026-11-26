export interface Competition {
  code: string;
  name: string;
  country: string;
  flag_code: string;
  espn_slug: string;
  is_knockout_capable: boolean;
  sort_order: number;
}

export interface Team {
  id: string;
  name: string;
  short_name: string;
  abbreviation: string;
  country: string | null;
  color_primary: string;
  color_secondary: string;
  elo_rating: number;
  attack_strength: number;
  defense_strength: number;
}

export interface TopScore {
  score: string;
  prob: number;
}

export interface PredictionFactor {
  id: number;
  team: "home" | "away" | "both";
  direction: "up" | "down" | "neutral";
  category: string;
  summary: string;
  impact: "kecil" | "sedang" | "besar";
  delta_pct: number;
  source_name: string;
  source_url: string | null;
  source_date: string | null;
}

export interface PredictionSummary {
  id: number;
  version: "H2" | "H1" | "LINEUP";
  p_home: number;
  p_draw: number;
  p_away: number;
  lambda_home: number;
  lambda_away: number;
  top_scores: TopScore[];
  ko_prob_home: number | null;
  ko_prob_away: number | null;
  confidence: "Tinggi" | "Sedang" | "Rendah";
  conclusion: string;
  model_source: string;
  created_at: string;
  factors?: PredictionFactor[];
}

export interface EvaluationSummary {
  actual_result: "H" | "D" | "A";
  predicted_result: "H" | "D" | "A";
  actual_score: string;
  predicted_score: string;
  correct_1x2: boolean;
  correct_score: boolean;
  brier: number;
  log_loss: number;
}

export interface MatchListItem {
  id: string;
  competition_code: string;
  competition_name: string;
  flag_code: string;
  season: string;
  matchday: string | null;
  stage: string | null;
  kickoff_utc: string;
  venue: string | null;
  city: string | null;
  referee: string | null;
  status: "SCHEDULED" | "LINEUP_READY" | "LIVE" | "FINISHED" | "POSTPONED";
  home_score: number | null;
  away_score: number | null;
  leg: number | null;
  agg_home: number | null;
  agg_away: number | null;
  home: Team;
  away: Team;
  prediction: PredictionSummary | null;
  evaluation: EvaluationSummary | null;
}

export interface FormEntry {
  match_ref: string;
  match_date: string;
  opponent_name: string;
  opponent_abbr: string | null;
  competition_name: string | null;
  is_home: boolean;
  gf: number;
  ga: number;
  xg_for: number | null;
  xg_against: number | null;
  result: "W" | "D" | "L";
}

export interface H2HEntry {
  past_date: string;
  competition_name: string | null;
  home_team: string;
  away_team: string;
  home_score: number;
  away_score: number;
}

export interface AvailabilityEntry {
  player_name: string;
  type: "injury" | "suspension" | "doubtful";
  detail: string | null;
  importance: "key" | "starter" | "rotation";
  source: string;
  source_url: string | null;
  updated_at: string;
}

export interface LineupPlayer {
  name: string;
  jersey: string;
  position: string;
  starter: boolean;
  formation_place?: number | string | null;
}

export interface LineupData {
  team_id: string;
  formation: string | null;
  players: LineupPlayer[];
  is_official: boolean;
  updated_at: string;
}

export interface NewsArticle {
  id: number;
  url: string;
  domain: string;
  source_name: string;
  title: string;
  summary: string | null;
  published_at: string;
}

export interface StandingRow {
  rank: number;
  team_id: string;
  team_name: string;
  team_short: string;
  team_abbr: string;
  color_primary: string;
  color_secondary: string;
  played: number;
  won: number;
  drawn: number;
  lost: number;
  gf: number;
  ga: number;
  gd: number;
  points: number;
  form: string | null;
  note: string | null;
}

export interface MatchDetail extends MatchListItem {
  home_form: FormEntry[];
  away_form: FormEntry[];
  h2h: H2HEntry[];
  home_availability: AvailabilityEntry[];
  away_availability: AvailabilityEntry[];
  home_lineup: LineupData | null;
  away_lineup: LineupData | null;
  news: NewsArticle[];
  standings_context: StandingRow[];
  prediction_history: PredictionSummary[];
}

export interface CalibrationBucket {
  bucket: string;
  count: number;
  predicted_pct: number;
  actual_pct: number;
}

export interface BacktestRow {
  competition_code: string;
  season: string;
  total_matches: number;
  accuracy_1x2: number;
  accuracy_score: number;
  brier_score: number;
  log_loss: number;
  calibration: CalibrationBucket[];
  computed_at: string;
}
