// Run: node tests/db-audit.cjs [name substring]
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { DatabaseSync } = require('node:sqlite');
const ts = require('typescript');
const root = path.resolve(__dirname, '..');
const temp = fs.mkdtempSync(path.join(process.env.TMPDIR || os.tmpdir(), 'kickodds-db-audit-'));
const now = new Date();
const iso = (hours = 0) => new Date(now.getTime() + hours * 3600000).toISOString();
const jobs = ['ingest_fixtures', 'ingest_squads_news', 'predict', 'evaluate'];
function load(file, env, fetch, adapter) {
  const mod = { exports: {} };
  const code = ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  }).outputText;
  vm.runInNewContext(code, {
    exports: mod.exports, module: mod, URL, URLSearchParams, Date, console, fetch,
    process: { env, cwd: () => root },
    require: (name) => name === '@/lib/db' ? adapter : name === 'next/server'
      ? { NextResponse: { json: (body, init) => ({ body, status: init?.status || 200 }) } } : require(name),
  }, { filename: file });
  return mod.exports;
}
const localEnv = (file) => ({ KICKODDS_DB_PATH: file });
const cloudEnv = { SUPABASE_URL: 'https://mock.invalid', SUPABASE_ANON_KEY: 'test-public-key' };
const json = (rows, range) => ({ ok: true, status: 200, json: async () => rows,
  headers: new Headers(range ? { 'Content-Range': range } : {}), text: async () => '' });
const team = (id) => ({ id, name: id, short_name: id, abbreviation: id });
const match = (id, kickoff = iso(1)) => ({ id, competition_code: 'EPL', season: '2026',
  status: 'FINISHED', kickoff_utc: kickoff, home_id: 'home', away_id: 'away',
  home: team('home'), away: team('away'), competitions: { name: 'Test', flag_code: 'gb' }, predictions: [], evaluations: [] });
function fixture() {
  const file = path.join(temp, `${Math.random()}.db`);
  const db = new DatabaseSync(file);
  const source = fs.readFileSync(path.join(root, '../worker/db.py'), 'utf8');
  db.exec(source.match(/SQLITE_SCHEMA = """([\s\S]*?)"""/)[1]);
  db.exec("INSERT INTO competitions(code,name,country,flag_code,espn_slug) VALUES('EPL','Test','UK','gb','test')");
  for (const id of ['home', 'away']) db.prepare('INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES(?,?,?,?,?)').run(id,id,id,id,iso());
  function addMatch(id, kickoff = iso(1), status = 'FINISHED') {
    db.prepare('INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc,status,updated_at) VALUES(?,?,?,?,?,?,?,?)')
      .run(id,'EPL','2026','home','away',kickoff,status,iso());
  }
  function prediction(id, created = iso(-1), latest = 1) {
    return Number(db.prepare("INSERT INTO predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,is_latest,created_at) VALUES(?,'H1',50,25,25,1,1,'Sedang','test',?,?)").run(id,latest,created).lastInsertRowid);
  }
  function evaluate(id, predictionId) {
    db.prepare("INSERT INTO evaluations VALUES(?,?,'EPL','H','H','1-0','1-0',1,1,0.2,0.4,?)").run(id,predictionId,iso());
  }
  function freshJobs() {
    for (const name of jobs) db.prepare("INSERT INTO pipeline_runs(job_name,status,ran_at) VALUES(?,'OK',?)").run(name,iso());
  }
  return { file, db, addMatch, prediction, evaluate, freshJobs };
}
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
test('F12 cloud pagination survives server cap with stable latest-only embed', async () => {
  const rows = Array.from({ length: 7 }, (_, i) => match(String(i)));
  const requests = [];
  const api = load('src/lib/db.ts', cloudEnv, async (raw, init) => {
    const q = new URL(raw).searchParams;
    requests.push(q);
    const start = Number(q.get('offset') || 0);
    const page = rows.slice(start, start + 2);
    return json(page, page.length ? `${start}-${start + page.length - 1}/${rows.length}` : `*/${rows.length}`);
  });
  const result = await api.getAllMatches();
  assert.equal(result.length, 7, 'server-capped page must not truncate fixtures');
  for (const q of requests) {
    assert.equal(q.get('order'), 'kickoff_utc.asc,id.asc');
    assert.equal(q.get('predictions.is_latest'), 'eq.true');
    assert.equal(q.get('predictions.limit'), '1');
    assert.ok(q.getAll('kickoff_utc').some(v => v.startsWith('gte.')));
    assert.ok(q.getAll('kickoff_utc').some(v => v.startsWith('lt.')));
  }
});
test('F13 missing storage health is 503 without local fallback', async () => {
  const api = load('src/lib/db.ts', localEnv(path.join(temp, 'missing.db')));
  const route = load('src/app/api/health/route.ts', {}, null, api);
  const result = await route.GET();
  assert.equal(result.status, 503);
  assert.equal(result.body.status, 'unavailable');
});
test('F13 unreadable storage health is 503 without leaking paths', async () => {
  const file = path.join(temp, 'corrupt.db'); fs.writeFileSync(file, 'not SQLite');
  const route = load('src/app/api/health/route.ts', {}, null, load('src/lib/db.ts', localEnv(file)));
  const result = await route.GET();
  assert.equal(result.status, 503);
  assert.ok(!JSON.stringify(result.body).includes(temp));
});
test('F13 readiness checks counts and latest status per required job', async () => {
  const f = fixture();
  try {
    const route = load('src/app/api/health/route.ts', {}, null, load('src/lib/db.ts', localEnv(f.file)));
    assert.equal((await route.GET()).status, 503, 'empty dataset not ready');
    f.addMatch('ready'); f.prediction('ready'); f.freshJobs();
    const ready = await route.GET();
    assert.equal(ready.status, 200);
    assert.equal(ready.body.matches_count, 1);
    assert.equal(ready.body.predictions_count, 1);
    assert.equal(ready.body.backtest_rows, 0, 'backtests not required for readiness');
    f.db.prepare("INSERT INTO pipeline_runs(job_name,status,ran_at) VALUES('predict','ERROR',?)").run(iso());
    assert.equal((await route.GET()).status, 503, 'new failed job cannot hide behind old OK');
    f.db.exec("DELETE FROM pipeline_runs WHERE job_name = 'predict'");
    f.db.prepare("INSERT INTO pipeline_runs(job_name,status,ran_at) VALUES('predict','OK',?)").run(iso(-24));
    assert.equal((await route.GET()).status, 503, 'stale mandatory job not ready');
  } finally { f.db.close(); }
});
test('F13 cloud readiness uses HEAD counts not entire matches', async () => {
  let heads = 0;
  const api = load('src/lib/db.ts', cloudEnv, async (raw, init) => {
    const u = new URL(raw);
    assert.equal(init.next.revalidate, 0);
    if (init.method === 'HEAD') { heads++; assert.equal(init.headers.Prefer, 'count=exact'); return json([], '0-0/2'); }
    assert.ok(u.pathname.endsWith('/pipeline_runs'));
    assert.equal(u.searchParams.get('limit'), '1');
    return json([{ ran_at: iso(), status: 'OK' }]);
  });
  const route = load('src/app/api/health/route.ts', {}, null, api);
  assert.equal((await route.GET()).status, 200);
  assert.equal(heads, 3);
});
test('F27 only prospective evaluated snapshots appear in track record', async () => {
  const f = fixture();
  try {
    f.addMatch('bad', iso(-2)); f.evaluate('bad', f.prediction('bad', iso(-1)));
    f.addMatch('good', iso(-2)); f.evaluate('good', f.prediction('good', iso(-3)));
    const api = load('src/lib/db.ts', localEnv(f.file));
    assert.deepEqual(Array.from(await api.getEvaluatedMatches(), m => m.id), ['good']);
  } finally { f.db.close(); }
});
test('F27 cloud filters evaluations before limit and sorts timestamp instants not strings', async () => {
  const row = match('cloud', '2026-12-02T20:00:00Z');
  row.predictions = [
    {id:1,created_at:'2026-12-02T19:00:00+02:00',is_latest:true},
    {id:2,created_at:'2026-12-02T18:00:00Z',is_latest:false},
    {id:3,created_at:'2026-12-02T21:00:00Z',is_latest:false}
  ];
  row.evaluations = [{prediction_id:2, actual_result:'H'}];
  const api = load('src/lib/db.ts', cloudEnv, async raw => {
    const q = new URL(raw).searchParams;
    assert.ok(q.get('select').includes('evaluations!inner(*)'));
    assert.equal(q.get('order'), 'kickoff_utc.desc,id.desc');
    return json(Number(q.get('offset')) === 0 ? [row] : [], '0-0/1');
  });
  const evaluated = await api.getEvaluatedMatches();
  assert.equal(evaluated.length, 1);
  assert.equal(evaluated[0].prediction.id, 2);
});
test('F21 corrected fixture hides old snapshot without rewriting archive', async () => {
  const f = fixture();
  try {
    f.addMatch('corrected', iso(-2)); f.evaluate('corrected', f.prediction('corrected', iso(-3)));
    f.db.prepare("UPDATE matches SET ext_ids=? WHERE id='corrected'").run(JSON.stringify({prediction_valid_after:iso(-2.5)}));
    const api = load('src/lib/db.ts', localEnv(f.file));
    assert.equal((await api.getEvaluatedMatches()).length, 0);
    assert.equal((await api.getMatchDetail('corrected')).prediction, null);
  } finally { f.db.close(); }
});
test('F26 relevant older news survives unrelated global news flood', async () => {
  const f = fixture();
  try {
    f.addMatch('detail');
    for (let i=0; i<125; i++) f.db.prepare("INSERT INTO news(url,domain,source_name,title,published_at,team_ids) VALUES(?,?,?,?,?,?)").run(`https://bbc.co.uk/${i}`, 'bbc.co.uk', 'BBC', 'unrelated', iso(), '[]');
    f.db.prepare("INSERT INTO news(url,domain,source_name,title,published_at,team_ids) VALUES(?,?,?,?,?,?)").run('https://bbc.co.uk/relevant', 'bbc.co.uk', 'BBC', 'relevant', iso(-1), '["home"]');
    f.db.prepare("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('home','Coach','injury','RSS',?)").run(iso());
    const detail = await load('src/lib/db.ts', localEnv(f.file)).getMatchDetail('detail');
    assert.equal(detail.news.length, 1);
    assert.equal(detail.news[0].title, 'relevant');
    assert.equal(detail.home_availability.length, 0);
  } finally { f.db.close(); }
});

(async () => {
  let failed = 0, passed = 0;
  try {
    for (const [name, fn] of tests.filter(([name]) => !process.argv[2] || name.includes(process.argv[2]))) {
      try { await fn(); console.log(`PASS ${name}`); passed++; }
      catch (err) { failed++; console.error(`FAIL ${name}\n${err.stack}`); }
    }
  } finally { fs.rmSync(temp, { recursive: true, force: true }); }
  console.log(`${passed} passed, ${failed} failed`);
  process.exitCode = failed ? 1 : 0;
})();
