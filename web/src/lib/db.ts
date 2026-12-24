import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import type {
  BacktestRow,
  EvaluationSummary,
  FormEntry,
  H2HEntry,
  LineupData,
  MatchDetail,
  MatchListItem,
  NewsArticle,
  PredictionFactor,
  PredictionSummary,
  StandingRow,
} from "./types";

// ============================================================
// Dual-Adapter: Supabase PostgREST (Cloud) -> SQLite (Local)
// ============================================================

function getSupabaseConfig(): { restBase: string; anonKey: string } | null {
  const rawUrl = (process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || "").trim();
  const anonKey = (process.env.SUPABASE_ANON_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || "").trim();
  if (!rawUrl || !anonKey) return null;
  const trimmed = rawUrl.replace(/\/+$/, "");
  const restBase = trimmed.endsWith("/rest/v1") ? trimmed : `${trimmed}/rest/v1`;
  return { restBase, anonKey };
}

export function getDataSource(): "supabase" | "sqlite" {
  return getSupabaseConfig() ? "supabase" : "sqlite";
}

async function sbSelect<T>(table: string, query: string, revalidateSec = 300, paginate = false): Promise<T[]> {
  const cfg = getSupabaseConfig();
  if (!cfg) throw new Error("Supabase not configured");

  const headers: Record<string, string> = {
    apikey: cfg.anonKey,
    Accept: "application/json",
  };
  // Legacy JWT keys use Bearer auth; new sb_publishable_* keys must only pass apikey
  if (cfg.anonKey.startsWith("eyJ")) {
    headers.Authorization = `Bearer ${cfg.anonKey}`;
  }

  const rows: T[] = [];
  let offset = 0;
  do {
    const pageQuery = paginate ? `${query}&limit=500&offset=${offset}` : query;
    const res = await fetch(`${cfg.restBase}/${table}?${pageQuery}`, {
      headers: paginate ? { ...headers, Prefer: "count=exact" } : headers,
      next: { revalidate: revalidateSec },
    });
    if (!res.ok) throw new Error(`Supabase GET ${table} failed (${res.status})`);
    const data = await res.json();
    if (!Array.isArray(data)) throw new Error(`Invalid Supabase response for ${table}`);
    rows.push(...(data as T[]));
    if (!paginate || data.length === 0) break;
    offset += data.length;
    const total = res.headers.get("content-range")?.split("/")[1];
    if (total && total !== "*" && offset >= Number(total)) break;
  } while (true);
  return rows;
}

function asArray<T>(val: T | T[] | null | undefined): T[] {
  if (!val) return [];
  return Array.isArray(val) ? val : [val];
}

function safeJson<T>(raw: unknown, fallback: T): T {
  if (raw == null) return fallback;
  if (typeof raw !== "string") return raw as T;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

type AnyRow = Record<string, unknown>;

// ============================================================
// Supabase PostgREST Mappers
// ============================================================

function mapSbPrediction(p: AnyRow): PredictionSummary {
  const rawFactors = asArray<AnyRow>(p.prediction_factors as AnyRow | AnyRow[] | undefined);
  const factors: PredictionFactor[] | undefined = rawFactors.length
    ? rawFactors
        .sort((a, b) => Number(a.id ?? 0) - Number(b.id ?? 0))
        .map((f) => ({
          id: Number(f.id),
          team: String(f.team) as PredictionFactor["team"],
          direction: String(f.direction) as PredictionFactor["direction"],
          category: String(f.category),
          summary: String(f.summary),
          impact: String(f.impact) as PredictionFactor["impact"],
          delta_pct: Number(f.delta_pct ?? 0),
          source_name: String(f.source_name),
          source_url: f.source_url != null ? String(f.source_url) : null,
          source_date: f.source_date != null ? String(f.source_date) : null,
        }))
    : undefined;

  return {
    id: Number(p.id),
    version: String(p.version) as PredictionSummary["version"],
    p_home: Number(p.p_home),
    p_draw: Number(p.p_draw),
    p_away: Number(p.p_away),
    lambda_home: Number(p.lambda_home),
    lambda_away: Number(p.lambda_away),
    top_scores: safeJson(p.top_scores, []),
    ko_prob_home: p.ko_prob_home != null ? Number(p.ko_prob_home) : null,
    ko_prob_away: p.ko_prob_away != null ? Number(p.ko_prob_away) : null,
    confidence: String(p.confidence) as PredictionSummary["confidence"],
    conclusion: String(p.conclusion),
    model_source: String(p.model_source ?? "dixon-coles+nlp"),
    created_at: String(p.created_at),
    factors,
  };
}

function mapSbMatch(r: AnyRow): MatchListItem {
  const comp = (r.competitions as AnyRow | null) ?? {};
  const home = (r.home as AnyRow | null) ?? {};
  const away = (r.away as AnyRow | null) ?? {};
  const validAfter = Date.parse(String(safeJson<AnyRow>(r.ext_ids, {}).prediction_valid_after ?? "0001-01-01"));
  const preds = asArray<AnyRow>(r.predictions as AnyRow | AnyRow[] | undefined).filter(p => Date.parse(String(p.created_at)) < Date.parse(String(r.kickoff_utc)) && Date.parse(String(p.created_at)) >= validAfter && !/(backfill|live|invalidated-fixture)/i.test(String(p.model_source)));
  const latestPredRow = preds.sort((a, b) => Date.parse(String(b.created_at)) - Date.parse(String(a.created_at)) || Number(b.id) - Number(a.id))[0];
  const evalRows = asArray<AnyRow>(r.evaluations as AnyRow | AnyRow[] | undefined);
  const evalRow = evalRows.find(e => Number(e.prediction_id) === Number(latestPredRow?.id));

  return {
    id: String(r.id),
    competition_code: String(r.competition_code),
    competition_name: String(comp.name ?? r.competition_code),
    flag_code: String(comp.flag_code ?? "eu"),
    season: String(r.season),
    matchday: r.matchday != null ? String(r.matchday) : null,
    stage: r.stage != null ? String(r.stage) : null,
    kickoff_utc: String(r.kickoff_utc),
    venue: r.venue != null ? String(r.venue) : null,
    city: r.city != null ? String(r.city) : null,
    referee: r.referee != null ? String(r.referee) : null,
    status: String(r.status) as MatchListItem["status"],
    home_score: r.home_score != null ? Number(r.home_score) : null,
    away_score: r.away_score != null ? Number(r.away_score) : null,
    leg: r.leg != null ? Number(r.leg) : null,
    agg_home: r.agg_home != null ? Number(r.agg_home) : null,
    agg_away: r.agg_away != null ? Number(r.agg_away) : null,
    home: {
      id: String(home.id ?? r.home_id),
      name: String(home.name ?? "Home"),
      short_name: String(home.short_name ?? home.name ?? "Home"),
      abbreviation: String(home.abbreviation ?? "HOM"),
      country: home.country != null ? String(home.country) : null,
      color_primary: String(home.color_primary ?? "#1E40AF"),
      color_secondary: String(home.color_secondary ?? "#FFFFFF"),
      elo_rating: Number(home.elo_rating ?? 1500),
      attack_strength: Number(home.attack_strength ?? 0),
      defense_strength: Number(home.defense_strength ?? 0),
    },
    away: {
      id: String(away.id ?? r.away_id),
      name: String(away.name ?? "Away"),
      short_name: String(away.short_name ?? away.name ?? "Away"),
      abbreviation: String(away.abbreviation ?? "AWY"),
      country: away.country != null ? String(away.country) : null,
      color_primary: String(away.color_primary ?? "#1E40AF"),
      color_secondary: String(away.color_secondary ?? "#FFFFFF"),
      elo_rating: Number(away.elo_rating ?? 1500),
      attack_strength: Number(away.attack_strength ?? 0),
      defense_strength: Number(away.defense_strength ?? 0),
    },
    prediction: latestPredRow ? mapSbPrediction(latestPredRow) : null,
    evaluation: evalRow
      ? {
          actual_result: String(evalRow.actual_result) as EvaluationSummary["actual_result"],
          predicted_result: String(evalRow.predicted_result) as EvaluationSummary["predicted_result"],
          actual_score: String(evalRow.actual_score),
          predicted_score: String(evalRow.predicted_score),
          correct_1x2: Boolean(evalRow.correct_1x2),
          correct_score: Boolean(evalRow.correct_score),
          brier: Number(evalRow.brier),
          log_loss: Number(evalRow.log_loss),
        }
      : null,
  };
}

const SB_MATCH_EMBED =
  "*,competitions(name,flag_code),home:teams!matches_home_id_fkey(*),away:teams!matches_away_id_fkey(*),predictions(*),evaluations(*)";

// ============================================================
// Local SQLite Fallback
// ============================================================

function resolveDbPath(): string {
  if (process.env.KICKODDS_DB_PATH) {
    return process.env.KICKODDS_DB_PATH;
  }
  const candidates = [
    path.resolve(process.cwd(), "..", "data", "kickodds.db"),
    path.resolve(process.cwd(), "data", "kickodds.db"),
    "D:\\KickOdds\\data\\kickodds.db",
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return candidates[0];
}

function openDb(): DatabaseSync | null {
  const dbPath = resolveDbPath();
  if (!fs.existsSync(dbPath)) return null;
  return new DatabaseSync(dbPath, { readOnly: true, timeout: 5000 });
}

function mapSqliteMatchRow(r: AnyRow): MatchListItem {
  const pred: PredictionSummary | null = r.pred_id
    ? {
        id: Number(r.pred_id),
        version: String(r.pred_version) as PredictionSummary["version"],
        p_home: Number(r.p_home),
        p_draw: Number(r.p_draw),
        p_away: Number(r.p_away),
        lambda_home: Number(r.lambda_home),
        lambda_away: Number(r.lambda_away),
        top_scores: safeJson(r.top_scores, []),
        ko_prob_home: r.ko_prob_home != null ? Number(r.ko_prob_home) : null,
        ko_prob_away: r.ko_prob_away != null ? Number(r.ko_prob_away) : null,
        confidence: String(r.confidence) as PredictionSummary["confidence"],
        conclusion: String(r.conclusion),
        model_source: String(r.model_source ?? "dixon-coles+nlp"),
        created_at: String(r.pred_created_at),
      }
    : null;

  const evaluation: EvaluationSummary | null = r.eval_actual_result
    ? {
        actual_result: String(r.eval_actual_result) as EvaluationSummary["actual_result"],
        predicted_result: String(r.eval_predicted_result) as EvaluationSummary["predicted_result"],
        actual_score: String(r.eval_actual_score),
        predicted_score: String(r.eval_predicted_score),
        correct_1x2: Boolean(r.eval_correct_1x2),
        correct_score: Boolean(r.eval_correct_score),
        brier: Number(r.eval_brier),
        log_loss: Number(r.eval_log_loss),
      }
    : null;

  return {
    id: String(r.id),
    competition_code: String(r.competition_code),
    competition_name: String(r.competition_name),
    flag_code: String(r.flag_code),
    season: String(r.season),
    matchday: r.matchday != null ? String(r.matchday) : null,
    stage: r.stage != null ? String(r.stage) : null,
    kickoff_utc: String(r.kickoff_utc),
    venue: r.venue != null ? String(r.venue) : null,
    city: r.city != null ? String(r.city) : null,
    referee: r.referee != null ? String(r.referee) : null,
    status: String(r.status) as MatchListItem["status"],
    home_score: r.home_score != null ? Number(r.home_score) : null,
    away_score: r.away_score != null ? Number(r.away_score) : null,
    leg: r.leg != null ? Number(r.leg) : null,
    agg_home: r.agg_home != null ? Number(r.agg_home) : null,
    agg_away: r.agg_away != null ? Number(r.agg_away) : null,
    home: {
      id: String(r.home_id),
      name: String(r.home_name),
      short_name: String(r.home_short),
      abbreviation: String(r.home_abbr),
      country: r.home_country != null ? String(r.home_country) : null,
      color_primary: String(r.home_cp),
      color_secondary: String(r.home_cs),
      elo_rating: Number(r.home_elo ?? 1500),
      attack_strength: Number(r.home_att ?? 0),
      defense_strength: Number(r.home_def ?? 0),
    },
    away: {
      id: String(r.away_id),
      name: String(r.away_name),
      short_name: String(r.away_short),
      abbreviation: String(r.away_abbr),
      country: r.away_country != null ? String(r.away_country) : null,
      color_primary: String(r.away_cp),
      color_secondary: String(r.away_cs),
      elo_rating: Number(r.away_elo ?? 1500),
      attack_strength: Number(r.away_att ?? 0),
      defense_strength: Number(r.away_def ?? 0),
    },
    prediction: pred,
    evaluation,
  };
}

const SQLITE_MATCH_SELECT = `
  SELECT
    m.id, m.competition_code, c.name AS competition_name, c.flag_code,
    m.season, m.matchday, m.stage, m.kickoff_utc, m.venue, m.city, m.referee,
    m.status, m.home_score, m.away_score, m.leg, m.agg_home, m.agg_away,
    th.id AS home_id, th.name AS home_name, th.short_name AS home_short, th.abbreviation AS home_abbr,
    th.country AS home_country, th.color_primary AS home_cp, th.color_secondary AS home_cs,
    th.elo_rating AS home_elo, th.attack_strength AS home_att, th.defense_strength AS home_def,
    ta.id AS away_id, ta.name AS away_name, ta.short_name AS away_short, ta.abbreviation AS away_abbr,
    ta.country AS away_country, ta.color_primary AS away_cp, ta.color_secondary AS away_cs,
    ta.elo_rating AS away_elo, ta.attack_strength AS away_att, ta.defense_strength AS away_def,
    p.id AS pred_id, p.version AS pred_version, p.p_home, p.p_draw, p.p_away,
    p.lambda_home, p.lambda_away, p.top_scores, p.ko_prob_home, p.ko_prob_away,
    p.confidence, p.conclusion, p.model_source, p.created_at AS pred_created_at,
    e.actual_result AS eval_actual_result, e.predicted_result AS eval_predicted_result,
    e.actual_score AS eval_actual_score, e.predicted_score AS eval_predicted_score,
    e.correct_1x2 AS eval_correct_1x2, e.correct_score AS eval_correct_score,
    e.brier AS eval_brier, e.log_loss AS eval_log_loss
  FROM matches m
  JOIN competitions c ON c.code = m.competition_code
  JOIN teams th ON th.id = m.home_id
  JOIN teams ta ON ta.id = m.away_id
  LEFT JOIN predictions p ON p.id = (SELECT pp.id FROM predictions pp WHERE pp.match_id=m.id AND julianday(pp.created_at)<julianday(m.kickoff_utc) AND pp.model_source NOT LIKE '%backfill%' AND pp.model_source NOT LIKE '%live%' AND pp.model_source != 'invalidated-fixture' AND julianday(pp.created_at)>=julianday(COALESCE(json_extract(m.ext_ids,'$.prediction_valid_after'),'0001-01-01')) ORDER BY julianday(pp.created_at) DESC,pp.id DESC LIMIT 1)
  LEFT JOIN evaluations e ON e.match_id = m.id AND e.prediction_id = p.id
`;

// ============================================================
// Public Async Data API
// ============================================================

export async function getAllMatches(
  compCode?: string,
  range: { from?: string; to?: string } = {}
): Promise<MatchListItem[]> {
  const from = range.from ?? new Date(Date.now() - 7 * 86400000).toISOString();
  const to = range.to ?? new Date(Date.now() + 8 * 86400000).toISOString();
  if (!Number.isFinite(Date.parse(from)) || !Number.isFinite(Date.parse(to)) || Date.parse(from) >= Date.parse(to)) {
    throw new Error("Invalid match date range");
  }
  if (getSupabaseConfig()) {
    const filter = compCode ? `&competition_code=eq.${encodeURIComponent(compCode)}` : "";
    const rows = await sbSelect<AnyRow>(
      "matches",
      `select=${encodeURIComponent(SB_MATCH_EMBED)}${filter}&kickoff_utc=gte.${encodeURIComponent(from)}&kickoff_utc=lt.${encodeURIComponent(to)}&order=kickoff_utc.asc,id.asc&predictions.is_latest=eq.true&predictions.order=created_at.desc,id.desc&predictions.limit=1`,
      300,
      true
    );
    return rows.map(mapSbMatch);
  }

  const db = openDb();
  if (!db) return [];
  try {
    const sql = `${SQLITE_MATCH_SELECT} WHERE julianday(m.kickoff_utc) >= julianday(?) AND julianday(m.kickoff_utc) < julianday(?)${compCode ? " AND m.competition_code = ?" : ""} ORDER BY m.kickoff_utc ASC, m.id ASC LIMIT 500 OFFSET ?`;
    const matches: MatchListItem[] = [];
    for (let offset = 0; ; offset += 500) {
      const args = compCode ? [from, to, compCode, offset] : [from, to, offset];
      const rows = db.prepare(sql).all(...args) as AnyRow[];
      matches.push(...rows.map(mapSqliteMatchRow));
      if (rows.length < 500) return matches;
    }
  } finally {
    db.close();
  }
}

export async function getMatchDetail(matchId: string): Promise<MatchDetail | null> {
  if (getSupabaseConfig()) {
    const detailSelect =
      "*,competitions(name,flag_code),home:teams!matches_home_id_fkey(*),away:teams!matches_away_id_fkey(*),predictions(*,prediction_factors(*)),evaluations(*)";
    const rows = await sbSelect<AnyRow>(
      "matches",
      `select=${encodeURIComponent(detailSelect)}&id=eq.${encodeURIComponent(matchId)}&limit=1`,
      120
    );
    if (!rows.length) return null;
    const raw = rows[0];
    const base = mapSbMatch(raw);

    const predHistory = asArray<AnyRow>(raw.predictions as AnyRow | AnyRow[] | undefined)
      .map(mapSbPrediction)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    if (base.prediction && predHistory.length > 0) {
      base.prediction.factors = predHistory.find(p => p.id === base.prediction?.id)?.factors;
    }

    const koEnc = encodeURIComponent(base.kickoff_utc);
    const [homeFormRaw, awayFormRaw, h2hRaw, lineupsRaw, newsRaw, standings] =
      await Promise.all([
        sbSelect<AnyRow>(
          "team_form",
          `team_id=eq.${encodeURIComponent(base.home.id)}&match_date=lt.${koEnc}&order=match_date.desc&limit=5`,
          120
        ),
        sbSelect<AnyRow>(
          "team_form",
          `team_id=eq.${encodeURIComponent(base.away.id)}&match_date=lt.${koEnc}&order=match_date.desc&limit=5`,
          120
        ),
        sbSelect<AnyRow>(
          "head_to_head",
          `match_id=eq.${encodeURIComponent(matchId)}&order=past_date.desc&limit=8`,
          120
        ),
        sbSelect<AnyRow>("lineups", `match_id=eq.${encodeURIComponent(matchId)}`, 60),
        sbSelect<AnyRow>("news", `is_hidden=eq.false&published_at=gte.${encodeURIComponent(new Date(Math.min(Date.now(), Date.parse(base.kickoff_utc)) - 7*86400000).toISOString())}&published_at=lte.${encodeURIComponent(new Date(Math.min(Date.now(), Date.parse(base.kickoff_utc))).toISOString())}&or=(team_ids.cs.${encodeURIComponent(JSON.stringify([base.home.id]))},team_ids.cs.${encodeURIComponent(JSON.stringify([base.away.id]))},competition_codes.cs.${encodeURIComponent(JSON.stringify([base.competition_code]))})&order=published_at.desc,id.desc`, 300, true),
        getStandings(base.competition_code),
      ]);

    const mapForm = (arr: AnyRow[]): FormEntry[] =>
      arr.map((f) => ({
        match_ref: String(f.match_ref),
        match_date: String(f.match_date),
        opponent_name: String(f.opponent_name),
        opponent_abbr: f.opponent_abbr != null ? String(f.opponent_abbr) : null,
        competition_name: f.competition_name != null ? String(f.competition_name) : null,
        is_home: Boolean(f.is_home),
        gf: Number(f.gf),
        ga: Number(f.ga),
        xg_for: f.xg_for != null ? Number(f.xg_for) : null,
        xg_against: f.xg_against != null ? Number(f.xg_against) : null,
        result: String(f.result) as FormEntry["result"],
      }));

    const mapLu = (teamId: string): LineupData | null => {
      const r = lineupsRaw.find((l) => String(l.team_id) === teamId);
      if (!r) return null;
      return {
        team_id: String(r.team_id),
        formation: r.formation != null ? String(r.formation) : null,
        players: safeJson(r.players, []),
        is_official: Boolean(r.is_official),
        updated_at: String(r.updated_at),
      };
    };

    const teamNews: NewsArticle[] = [];
    const compNews: NewsArticle[] = [];
    for (const n of newsRaw) {
      const tids = safeJson<string[]>(n.team_ids, []);
      const ccodes = safeJson<string[]>(n.competition_codes, []);
      const item: NewsArticle = {
        id: Number(n.id),
        url: String(n.url),
        domain: String(n.domain),
        source_name: String(n.source_name),
        title: String(n.title),
        summary: n.summary != null ? String(n.summary) : null,
        published_at: String(n.published_at),
      };
      if (tids.includes(base.home.id) || tids.includes(base.away.id)) teamNews.push(item);
      else if (ccodes.includes(base.competition_code)) compNews.push(item);
    }

    return {
      ...base,
      home_form: mapForm(homeFormRaw),
      away_form: mapForm(awayFormRaw),
      h2h: h2hRaw.map((h) => ({
        past_date: String(h.past_date),
        competition_name: h.competition_name != null ? String(h.competition_name) : null,
        home_team: String(h.home_team),
        away_team: String(h.away_team),
        home_score: Number(h.home_score),
        away_score: Number(h.away_score),
      })),
      home_availability: [],
      away_availability: [],
      home_lineup: mapLu(base.home.id),
      away_lineup: mapLu(base.away.id),
      news: [...teamNews, ...compNews].slice(0, 12),
      standings_context: standings,
      prediction_history: predHistory,
    };
  }

  // Local SQLite path
  const db = openDb();
  if (!db) return null;
  try {
    const row = db.prepare(`${SQLITE_MATCH_SELECT} WHERE m.id = ?`).get(matchId) as AnyRow | undefined;
    if (!row) return null;
    const base = mapSqliteMatchRow(row);

    const predRows = db
      .prepare("SELECT * FROM predictions WHERE match_id = ? ORDER BY created_at DESC")
      .all(matchId) as AnyRow[];

    const predictionHistory: PredictionSummary[] = predRows.map((pr) => {
      const fRows = db
        .prepare("SELECT * FROM prediction_factors WHERE prediction_id = ? ORDER BY id ASC")
        .all(Number(pr.id)) as AnyRow[];
      return {
        ...mapSbPrediction(pr),
        factors: fRows.map((f) => ({
          id: Number(f.id),
          team: String(f.team) as PredictionFactor["team"],
          direction: String(f.direction) as PredictionFactor["direction"],
          category: String(f.category),
          summary: String(f.summary),
          impact: String(f.impact) as PredictionFactor["impact"],
          delta_pct: Number(f.delta_pct ?? 0),
          source_name: String(f.source_name),
          source_url: f.source_url != null ? String(f.source_url) : null,
          source_date: f.source_date != null ? String(f.source_date) : null,
        })),
      };
    });

    if (base.prediction && predictionHistory.length > 0) {
      base.prediction.factors = predictionHistory.find(p => p.id === base.prediction?.id)?.factors;
    }

    const fetchForm = (teamId: string): FormEntry[] =>
      (
        db
          .prepare("SELECT * FROM team_form WHERE team_id = ? AND match_date < ? ORDER BY match_date DESC LIMIT 5")
          .all(teamId, base.kickoff_utc) as AnyRow[]
      ).map((f) => ({
        match_ref: String(f.match_ref),
        match_date: String(f.match_date),
        opponent_name: String(f.opponent_name),
        opponent_abbr: f.opponent_abbr != null ? String(f.opponent_abbr) : null,
        competition_name: f.competition_name != null ? String(f.competition_name) : null,
        is_home: Boolean(f.is_home),
        gf: Number(f.gf),
        ga: Number(f.ga),
        xg_for: f.xg_for != null ? Number(f.xg_for) : null,
        xg_against: f.xg_against != null ? Number(f.xg_against) : null,
        result: String(f.result) as FormEntry["result"],
      }));

    const h2h: H2HEntry[] = (
      db.prepare("SELECT * FROM head_to_head WHERE match_id = ? ORDER BY past_date DESC LIMIT 8").all(matchId) as AnyRow[]
    ).map((h) => ({
      past_date: String(h.past_date),
      competition_name: h.competition_name != null ? String(h.competition_name) : null,
      home_team: String(h.home_team),
      away_team: String(h.away_team),
      home_score: Number(h.home_score),
      away_score: Number(h.away_score),
    }));

    const fetchLineup = (teamId: string): LineupData | null => {
      const r = db
        .prepare("SELECT * FROM lineups WHERE match_id = ? AND team_id = ?")
        .get(matchId, teamId) as AnyRow | undefined;
      if (!r) return null;
      return {
        team_id: String(r.team_id),
        formation: r.formation != null ? String(r.formation) : null,
        players: safeJson(r.players, []),
        is_official: Boolean(r.is_official),
        updated_at: String(r.updated_at),
      };
    };

    const allNews = db
      .prepare(`SELECT * FROM news WHERE is_hidden = 0
        AND julianday(published_at) BETWEEN julianday(?) - 7 AND julianday(?)
        AND (EXISTS (SELECT 1 FROM json_each(news.team_ids) WHERE value IN (?,?))
          OR EXISTS (SELECT 1 FROM json_each(news.competition_codes) WHERE value=?))
        ORDER BY published_at DESC,id DESC`)
      .all(new Date(Math.min(Date.now(), Date.parse(base.kickoff_utc))).toISOString(), new Date(Math.min(Date.now(), Date.parse(base.kickoff_utc))).toISOString(), base.home.id, base.away.id, base.competition_code) as AnyRow[];
    const teamNews: NewsArticle[] = [];
    const compNews: NewsArticle[] = [];
    for (const n of allNews) {
      const tids = safeJson<string[]>(n.team_ids, []);
      const ccodes = safeJson<string[]>(n.competition_codes, []);
      const item: NewsArticle = {
        id: Number(n.id),
        url: String(n.url),
        domain: String(n.domain),
        source_name: String(n.source_name),
        title: String(n.title),
        summary: n.summary != null ? String(n.summary) : null,
        published_at: String(n.published_at),
      };
      if (tids.includes(base.home.id) || tids.includes(base.away.id)) teamNews.push(item);
      else if (ccodes.includes(base.competition_code)) compNews.push(item);
    }

    const standings = await getStandings(base.competition_code);

    return {
      ...base,
      home_form: fetchForm(base.home.id),
      away_form: fetchForm(base.away.id),
      h2h,
      home_availability: [],
      away_availability: [],
      home_lineup: fetchLineup(base.home.id),
      away_lineup: fetchLineup(base.away.id),
      news: [...teamNews, ...compNews].slice(0, 12),
      standings_context: standings,
      prediction_history: predictionHistory,
    };
  } finally {
    db.close();
  }
}

export async function getStandings(compCode: string): Promise<StandingRow[]> {
  if (getSupabaseConfig()) {
    const sel = "*,team:teams(name,short_name,abbreviation,color_primary,color_secondary)";
    const rows = await sbSelect<AnyRow>(
      "standings",
      `select=${encodeURIComponent(sel)}&competition_code=eq.${encodeURIComponent(compCode)}&order=rank.asc`
    );
    // Deduplicate if multiple seasons exist: keep most recently updated season
    if (!rows.length) return [];
    const latestSeason = rows.reduce((best, r) =>
      String(r.updated_at ?? "") > String(best.updated_at ?? "") ? r : best
    ).season;

    return rows
      .filter((r) => r.season === latestSeason)
      .sort((a, b) => Number(a.rank) - Number(b.rank))
      .map((r) => {
        const t = (r.team as AnyRow | null) ?? {};
        return {
          rank: Number(r.rank),
          team_id: String(r.team_id),
          team_name: String(t.name ?? "Team"),
          team_short: String(t.short_name ?? t.name ?? "Team"),
          team_abbr: String(t.abbreviation ?? "FC"),
          color_primary: String(t.color_primary ?? "#1E40AF"),
          color_secondary: String(t.color_secondary ?? "#FFFFFF"),
          played: Number(r.played),
          won: Number(r.won),
          drawn: Number(r.drawn),
          lost: Number(r.lost),
          gf: Number(r.gf),
          ga: Number(r.ga),
          gd: Number(r.gd),
          points: Number(r.points),
          form: r.form != null ? String(r.form) : null,
          note: r.note != null ? String(r.note) : null,
        };
      });
  }

  const db = openDb();
  if (!db) return [];
  try {
    const rows = db
      .prepare(
        `
        SELECT s.*, t.name AS team_name, t.short_name AS team_short,
               t.abbreviation AS team_abbr, t.color_primary, t.color_secondary
        FROM standings s
        JOIN teams t ON t.id = s.team_id
        WHERE s.competition_code = ?
          AND s.season = (SELECT season FROM standings WHERE competition_code = ? ORDER BY updated_at DESC LIMIT 1)
        ORDER BY s.rank ASC
        `
      )
      .all(compCode, compCode) as AnyRow[];
    return rows.map((r) => ({
      rank: Number(r.rank),
      team_id: String(r.team_id),
      team_name: String(r.team_name),
      team_short: String(r.team_short),
      team_abbr: String(r.team_abbr),
      color_primary: String(r.color_primary),
      color_secondary: String(r.color_secondary),
      played: Number(r.played),
      won: Number(r.won),
      drawn: Number(r.drawn),
      lost: Number(r.lost),
      gf: Number(r.gf),
      ga: Number(r.ga),
      gd: Number(r.gd),
      points: Number(r.points),
      form: r.form != null ? String(r.form) : null,
      note: r.note != null ? String(r.note) : null,
    }));
  } finally {
    db.close();
  }
}

export async function getBacktestResults(): Promise<BacktestRow[]> {
  if (getSupabaseConfig()) {
    const rows = await sbSelect<AnyRow>("backtest_results", "order=competition_code.asc,season.asc");
    return rows
      .map((r) => ({
        competition_code: String(r.competition_code),
        season: String(r.season),
        total_matches: Number(r.total_matches),
        accuracy_1x2: Number(r.accuracy_1x2),
        accuracy_score: Number(r.accuracy_score),
        brier_score: Number(r.brier_score),
        log_loss: Number(r.log_loss),
        calibration: safeJson(r.calibration, []),
        computed_at: String(r.computed_at),
      }))
      .sort((a, b) => (a.competition_code === "ALL" ? -1 : b.competition_code === "ALL" ? 1 : 0));
  }

  const db = openDb();
  if (!db) return [];
  try {
    const rows = db
      .prepare("SELECT * FROM backtest_results ORDER BY CASE WHEN competition_code='ALL' THEN 0 ELSE 1 END, competition_code, season")
      .all() as AnyRow[];
    return rows.map((r) => ({
      competition_code: String(r.competition_code),
      season: String(r.season),
      total_matches: Number(r.total_matches),
      accuracy_1x2: Number(r.accuracy_1x2),
      accuracy_score: Number(r.accuracy_score),
      brier_score: Number(r.brier_score),
      log_loss: Number(r.log_loss),
      calibration: safeJson(r.calibration, []),
      computed_at: String(r.computed_at),
    }));
  } finally {
    db.close();
  }
}

export async function getEvaluatedMatches(): Promise<MatchListItem[]> {
  if (getSupabaseConfig()) {
    const rows = await sbSelect<AnyRow>(
      "matches",
      `select=${encodeURIComponent(SB_MATCH_EMBED.replace("evaluations(*)", "evaluations!inner(*)"))}&status=eq.FINISHED&order=kickoff_utc.desc,id.desc`,
      300, true
    );
    return rows.map(mapSbMatch).filter((m) => m.evaluation !== null).slice(0, 60);
  }

  const db = openDb();
  if (!db) return [];
  try {
    const rows = db
      .prepare(`${SQLITE_MATCH_SELECT} WHERE e.match_id IS NOT NULL AND m.status='FINISHED' ORDER BY m.kickoff_utc DESC,m.id DESC LIMIT 60`)
      .all() as AnyRow[];
    return rows.map(mapSqliteMatchRow);
  } finally {
    db.close();
  }
}


export async function getReadiness() {
  const required = ["ingest_fixtures", "ingest_squads_news", "predict", "evaluate"];
  const cfg = getSupabaseConfig();
  let counts: number[];
  let jobs: AnyRow[];
  if (cfg) {
    const headers: Record<string, string> = { apikey: cfg.anonKey, Prefer: "count=exact" };
    if (cfg.anonKey.startsWith("eyJ")) headers.Authorization = `Bearer ${cfg.anonKey}`;
    counts = await Promise.all(["matches", "predictions", "backtest_results"].map(async table => {
      const res = await fetch(`${cfg.restBase}/${table}?select=id`, { method: "HEAD", headers, next: { revalidate: 0 } });
      if (!res.ok) throw new Error("Storage count unavailable");
      const total = Number(res.headers.get("content-range")?.split("/")[1]);
      if (!Number.isFinite(total)) throw new Error("Storage count unavailable");
      return total;
    }));
    jobs = await Promise.all(required.map(async name => (await sbSelect<AnyRow>("pipeline_runs", `select=ran_at,status&job_name=eq.${name}&order=ran_at.desc,id.desc&limit=1`, 0))[0] ?? {}));
  } else {
    const db = openDb();
    if (!db) throw new Error("Storage unavailable");
    try {
      counts = ["matches", "predictions", "backtest_results"].map(table => Number((db.prepare(`SELECT count(*) AS n FROM ${table}`).get() as AnyRow).n));
      jobs = required.map(name => db.prepare("SELECT ran_at,status FROM pipeline_runs WHERE job_name=? ORDER BY julianday(ran_at) DESC,id DESC LIMIT 1").get(name) as AnyRow ?? {});
    } finally { db.close(); }
  }
  const fresh = jobs.every(job => job.status === "OK" && Date.now() - Date.parse(String(job.ran_at)) >= -60000 && Date.now() - Date.parse(String(job.ran_at)) < 12 * 3600000);
  const ready = counts[0] > 0 && counts[1] > 0 && fresh;
  return { status: ready ? "ok" : "degraded", data_source: getDataSource(), matches_count: counts[0], predictions_count: counts[1], backtest_rows: counts[2], latest_sync_utc: jobs.map(j => String(j.ran_at ?? "")).sort()[0] || null };
}

export async function getLatestPipelineSync(): Promise<string | null> {
  if (getSupabaseConfig()) {
    const rows = await sbSelect<AnyRow>(
      "pipeline_runs",
      "select=ran_at&status=eq.OK&order=id.desc&limit=1",
      120
    );
    return rows[0]?.ran_at ? String(rows[0].ran_at) : null;
  }

  const db = openDb();
  if (!db) return null;
  try {
    const r = db
      .prepare("SELECT ran_at FROM pipeline_runs WHERE status = 'OK' ORDER BY id DESC LIMIT 1")
      .get() as AnyRow | undefined;
    return r?.ran_at ? String(r.ran_at) : null;
  } finally {
    db.close();
  }
}
