const assert = require('node:assert/strict');
const { test } = require('node:test');
const { load, mount, elements, text, match } = require('./frontend-helpers.cjs');

const prediction = Object.freeze({ id: 1, version: 'LINEUP', p_home: 70, p_draw: 20, p_away: 10,
  lambda_home: 2, lambda_away: 1, top_scores: Object.freeze([{ score: '2-1', prob: 14 }]),
  confidence: 'Tinggi', conclusion: 'Unggulan kuat; keyakinan tinggi.', model_source: 'dixon-coles-v5',
  ko_prob_home: null, ko_prob_away: null, created_at: '2026-12-02T12:00:00Z' });

test('card denies high badge even for v5 and keeps raw model estimates', () => {
  const tree = mount('src/components/MatchCard.tsx', 'MatchCard', { match: { ...match, prediction } }).render();
  assert.match(text(tree), /Belum terverifikasi/);
  assert.doesNotMatch(text(tree), /Tinggi|Unggulan kuat/);
  assert.match(text(tree), /70%/);
  assert.equal(prediction.confidence, 'Tinggi');
});

test('detail replaces stored strong conclusion and labels historical snapshots unverified', () => {
  const raw = Object.freeze({ ...match, prediction, prediction_history: [prediction, { ...prediction, id: 2, model_source: 'legacy' }] });
  const before = JSON.stringify(raw);
  const tree = mount('src/components/MatchDetailTabs.tsx', 'MatchDetailTabs', { match: raw }).render();
  assert.doesNotMatch(text(tree), /Unggulan kuat|keyakinan tinggi|Keyakinan Tinggi/);
  assert.match(text(tree), /Estimasi model 1X2: kandang 70%, seri 20%, tandang 10%/);
  const rows = elements(tree, node => node.type === 'tr').slice(1);
  assert.equal(rows.length, 2);
  for (const row of rows) assert.match(text(row), /Belum terverifikasi/);
  assert.equal(JSON.stringify(raw), before);
});

test('home KPI never associates upcoming raw high confidence with historical rates', async () => {
  const db = { getAllMatches: async () => [{ ...match, status: 'LIVE', prediction }], getLatestPipelineSync: async () => null,
    getBacktestResults: async () => [{ competition_code: 'CONF', season: 'Tinggi', accuracy_1x2: 88 }] };
  const tree = await load('src/app/page.tsx', { '@/lib/db': db }).default();
  assert.doesNotMatch(text(tree), /Unggulan Kuat|88%|baseline domestik/);
  assert.match(text(tree), /Belum terverifikasi/);
  assert.match(text(tree), /0/);
});

test('percentages are labeled model estimates, not observed success rates', () => {
  const tree = load('src/components/ProbBar.tsx').ProbBar({ pHome: 70, pDraw: 20, pAway: 10 });
  assert.match(text(tree), /Estimasi model/);
  assert.match(tree.props['aria-label'], /Estimasi model.*70%/);
  const detail = mount('src/components/MatchDetailTabs.tsx', 'MatchDetailTabs', {
    match: { ...match, prediction: { ...prediction, ko_prob_home: 80, ko_prob_away: 20 } }
  }).render();
  assert.match(text(detail), /Estimasi model matriks/);
  assert.match(text(detail), /Estimasi model lolos/);
});

test('historical tiers retain raw labels as archives, never promote stronger accuracy', async () => {
  const bt = { competition_code: 'ALL', season: '2024', total_matches: 20, accuracy_1x2: 55,
    accuracy_score: 10, brier_score: 0.2, log_loss: 1, calibration: [] };
  const db = { getBacktestResults: async () => [bt, { ...bt, competition_code: 'CONF', season: 'Tinggi' }],
    getEvaluatedMatches: async () => [{ ...match, prediction, evaluation: { predicted_score: '2-1', actual_score: '1-0', correct_1x2: true, correct_score: false, brier: 0.2 } }] };
  const tree = await load('src/app/track-record/page.tsx', { '@/lib/db': db }).default();
  assert.doesNotMatch(text(tree), /ketepatan model jauh lebih tinggi|Keyakinan Tinggi/);
  assert.match(text(tree), /Label arsip: Tinggi/);
  assert.match(text(tree), /Belum terverifikasi/);
  assert.match(text(tree), /Estimasi model 1X2/);
  assert.match(text(tree), /bukan validasi keyakinan/);
  assert.match(text(tree), /Tepat 1X2/);
});

test('detail separates correct result from incorrect exact score', async () => {
  const evaluated = { ...match, status: 'FINISHED', evaluation: { correct_1x2: true, correct_score: false, predicted_score: '2-1' } };
  const db = { getMatchDetail: async () => evaluated };
  const page = load('src/app/match/[id]/page.tsx', { '@/lib/db': db }).default;
  const tree = await page({ params: Promise.resolve({ id: 'test' }) });
  assert.match(text(tree), /Tepat 1X2; skor meleset \(2-1\)/);
  assert.doesNotMatch(text(tree), /Prediksi Tepat \(2-1\)/);
  evaluated.evaluation.correct_score = true;
  assert.match(text(await page({ params: Promise.resolve({ id: 'test' }) })), /Tepat Skor \(2-1\)/);
});

test('methodology does not equate model estimates with observed frequencies', () => {
  const tree = load('src/app/about/page.tsx').default();
  assert.doesNotMatch(text(tree), /tetap akan gagal menang sekitar 3/);
  assert.match(text(tree), /estimasi model, bukan tingkat keberhasilan teramati/);
});

test('presentation denies promotion for every source without changing frozen snapshots', () => {
  const { getPredictionPresentation } = load('src/lib/prediction-presentation.ts');
  for (const model_source of ['', 'dixon-coles+gemini', 'dixon-coles+nlp', 'dixon-coles-v4', 'dixon-coles-v5', 'future-verified']) {
    for (const confidence of ['Tinggi', 'Sedang', 'Rendah', 'unknown']) {
      const raw = Object.freeze({ ...prediction, model_source, confidence, verified: true });
      const before = JSON.stringify(raw);
      const display = getPredictionPresentation(raw);
      assert.equal(display.highConfidence, false);
      assert.equal(display.confidenceLabel, 'Belum terverifikasi');
      assert.match(display.summary, /Estimasi model 1X2: kandang 70%, seri 20%, tandang 10%/);
      assert.doesNotMatch(display.summary, /Unggulan kuat|keyakinan tinggi/);
      assert.equal(JSON.stringify(raw), before);
    }
  }
  assert.equal(getPredictionPresentation(null).highConfidence, false);
  assert.equal(getPredictionPresentation(undefined).highConfidence, false);
});
