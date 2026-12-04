# Local prediction replay and snapshot holdout audit

## Run offline

Use explicit local SQLite copy, never production pipeline:

```bash
python worker/replay.py D:/path/to/copy.db --prediction-id 123
python worker/replay.py D:/path/to/copy.db --split 2026-11-27T00:00:00Z
python -m unittest discover -s worker/tests -p test_replay_audit.py -v
```

`replay.py` opens `mode=ro`, never imports `config`, loads `.env`, calls sources, refits models, or contacts Gemini. Missing archive returns `legacy_nonreplayable_or_missing` with exit 1. Invalid DB/input returns exit 2. Successful replay returns exit 0 only when artifact self-check and persisted prediction fields match (percentages, rounded lambdas, scorelines, confidence, knockout probabilities, conclusion); missing/mutated prediction returns exit 1; holdout audit reports coverage even when no eligible history exists.

## New predictions

`predict.run` stores `prediction_inputs` within same SQLite transaction as prediction and factors. No separate commit. Archive failure aborts publication transaction. Table created lazily by `model/replay_archive.py`, not `db.py`:

```sql
CREATE TABLE prediction_inputs (
  prediction_id INTEGER PRIMARY KEY REFERENCES predictions(id),
  schema_version INTEGER NOT NULL,
  artifact TEXT NOT NULL,
  sha256 TEXT NOT NULL
);
```

Triggers reject UPDATE, DELETE, and INSERT OR REPLACE over existing ID. SHA-256 checks exact serialized JSON on load. This detects accidental corruption, not malicious DB-owner tampering. No archives fabricated for old rows. Private cloud sync/restore now preserves this side-table and exact TEXT/checksum; see `SYNC.md`. Requires sync schema version 2 migration before worker rollout.

Version 1 artifact contains:

- Full fitted Elo engine state and all fitted competition Dixon-Coles parameters, including venue residuals.
- Exact resolved numeric base arguments, feature multipliers in application order, rho, temperature, aggregate context.
- Match identity, fetched form rows and derived form features, standings, H2H, news bundles, lineups, resolved rotation/rest, disabled availability inputs.
- Validated qualitative result and factors. When LLM attempted: exact prompt/request JSON including generation config, candidate models, each HTTP status/raw response, successful model, exception types without request URLs or credentials. NLP-only mode records no invented prompt/response.
- Pure conclusion context, unrounded probabilities/lambdas, rounded percentages, six scorelines, confidence, knockout probabilities, conclusion.
- Code hashes, Python/package versions, history count/hash, cutoff, fit window/config and DC source competitions. Full historical source corpus is not duplicated; fitted state is frozen instead.

Production and replay both call `model.numeric.predict_snapshot`, which calls existing shared `base_lambdas` and `finish_prediction`. Conclusion renderer moved unchanged to pure `model/conclusion.py`; research re-exports it for compatibility. Replay consumes frozen qualitative multipliers and conclusion note, not a new LLM generation or a reclassification of current news. Feature extraction and model refitting are not rerun: archives hold their exact resolved outputs and source rows where available. Floating outputs compare exactly in current runtime; different library/platform versions may fail comparison. Provenance records versions but does not install or execute archived code.

## Chronological validation

One eligible snapshot per finished match: last strict pre-kickoff prediction, honoring `prediction_valid_after` and excluding backfill/live/invalidated-fixture sources. No fallback to older replayable rows when latest eligible row lacks archive. Frozen fixture identity must match current fixture; archive checksum and replay output must match persisted prediction. All matches without eligible snapshots remain counted as `no_history`; eligible legacy rows count as `legacy_nonreplayable`, never reconstructed.

Explicit `--split` separates kickoff timestamps: before split trains; at/after split holds out. Training additionally requires current result `updated_at` strictly before split, conservatively excluding late-recorded/corrected results. Temperature search is fixed grid 0.70 through 1.50, step 0.01, minimizing training log loss. Ties prefer 1.0. Holdout labels never select temperature. Both archived-temperature and training-fitted metrics report Brier, log loss, 1X2 and primary-score accuracy; accuracy units are fractions. No fitted temperature is published or persisted. Empty training reports `no_training_history`, null temperature, null fitted holdout metrics. Small samples are not evidence of improvement.

This validates frozen prospective production snapshots, not historical full-feature parity. Existing `backtest.py` still uses numerical historical inputs, different fitting schedule, and unavailable standings/news/lineup history. Existing default temperature 1.12 is not thereby proven out of sample. No retrospective LLM/news/roster reconstruction, no claims of fitted schedule validation, no automatic calibration rollout.

## Actual local coverage checked

Read-only backup of existing `data/kickodds.db`, split `2026-11-27T00:00:00Z`:

- 102 finished matches; 21 no eligible prospective history.
- 81 eligible legacy predictions, explicitly nonreplayable.
- 0 replayable archives; training 0, holdout 0; temperature not fitted; metrics null.

Original DB byte hash unchanged after backup/audit. These are coverage counts, not model-performance results. New tests use explicitly synthetic in-memory fixtures; no synthetic archives written to original DB.

Verification: replay audit suite passed 6 tests. Integrated worker suite passed 91 tests via `python worker/tests/run_offline.py`, with `.env` existence suppressed and socket connect blocked. `py_compile` passed for all seven changed Python files. `git diff --check` passed; Git printed only existing LF/CRLF notices.
