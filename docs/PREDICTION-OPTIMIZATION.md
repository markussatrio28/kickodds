# Prediction optimization validation

## Scope

Optimization assessed 2026-12-04. Correctness and confidence honesty are separate from improved predictive accuracy. No perfect-prediction guarantee. Confidence concerns 90-minute 1X2, not exact score or knockout qualification.

## Frozen historical proxy

Cached OpenFootball top-five leagues, 2023-24 through 2025-26. Each date's forecasts precede every result update for that date. Dixon-Coles uses prior dates only; Elo/form update after forecasts. Calibration training: 2024-25 (1,732 forecasts). Holdout: 2025-26 (1,751 forecasts). This is a numeric historical proxy, NOT full production-feature or prospective validation. Holdout inspected once for the declared candidates; do not retune against it or present future comparisons on it as fresh holdout results.

| Candidate | Holdout accuracy | Log loss | Brier |
|---|---:|---:|---:|
| Existing T=1.12, existing selector | 51.5705% | 0.9993154661 | 0.1987467771 |
| T=1.12, probability argmax | 51.2279% | 0.9993154661 | 0.1987467771 |
| Training-fitted T=0.99, argmax | 51.2279% | 0.9978103931 | 0.1983817678 |
| Correct clipping gradient, T=1.12, existing selector | 51.5705% | 0.9993155282 | 0.1987467920 |

Argmax replacement rejected: lower observed accuracy on this cohort. T=0.99 not promoted: small probability-metric gain in proxy is not sufficient evidence for full production, and this candidate also changed selector. Secondary paired date-block bootstrap (2,000 replicates, seed20261204,178 date blocks) for fitted-minus-baseline log loss gives95% interval [-0.00385015,0.00078387], crossing zero. Keeping the legacy selector with fitted temperature yields900/1,751 correct versus903/1,751 baseline. This is descriptive analysis on the already-inspected holdout, not a new untouched validation. Existing T=1.12 retained; it is not established as prospectively calibrated. Optimizer clipping-gradient correction retained as mathematical correctness fix, not accuracy improvement. Nonconverged/nonfinite fits now abort rather than publish unreliable strengths. Numerical differences in proxy negligible; hit count unchanged.

At existing T=1.12, 65/77 historical holdout forecasts with maximum probability >=70% won (84.42%). This small, proxy-only, pooled cohort does NOT certify production high confidence; no per-league/model/lineup approval follows from it.

Source hashes, per-match frozen forecasts, before/after reports retained outside repository at `D:/KickOdds-backups/optimization-20261204/`. No production DB modifications used for this benchmark.

## New confidence policy

New predictions identify `dixon-coles-v5` and archive explicit policy inputs. Missing policy keeps exact legacy behavior for immutable replay. Old records never relabeled in storage. Compatibility checked against 108 real archived snapshots plus literal regression fixtures.

Conservative operational gate (not a statistically guaranteed win rate): probability at least70%; both teams fitted; five form matches each; two complete official, unique11-player starting lineups timestamped no later than input cutoff. Evidence uses one eligible pre-kickoff archived prediction per finished match, same competition/model, LINEUP horizon, calibration temperature and 10-point probability band, results known before cutoff and kickoff within180 days. Code/predictor hashes, Python/package versions must match; missing provenance denies eligibility. Archived form/fitted strengths and lineups are rechecked, not only a policy boolean; official lineup age is at most6 hours. LLM-derived cohorts cannot certify confidence until configuration equivalence is proven; deterministic NLP only. Minimum100 observations; Wilson95% lower bound at least70%; observed-minus-mean forecast probability within5 percentage points. These are predeclared safeguards, not thresholds optimized for a claimed result. Correlated matches and repeated monitoring limit nominal interval interpretation.

Public promotion remains withheld without a public verified-evidence contract. Historical stored labels, clean ingestion timestamps and health200 alone never establish reliability. Next step is collecting untouched prospective forecasts including losses, then a frozen chronological calibration/validation cycle. No improvement in production hit rate has been demonstrated.
