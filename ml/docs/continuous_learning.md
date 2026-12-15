# Continuous learning subsystem

## Architecture and boundaries

The subsystem runs inside the existing Python ML process. It adds handlers to the existing router; framing remains four-byte unsigned big-endian length plus UTF-8 JSON on `127.0.0.1:8765`. It opens no listener and imports no Discord package.

```text
TCP -> Router -> classification -> locked inference bundle
              -> learning -> LearningService -> AtomicJSONStore
                            -> TrainingOrchestrator -> one worker process
                            -> ModelRegistry -> activation/rollback
```

`uncertainty.py` computes uncertainty; `identity.py` owns stable identities; `consensus.py` produces masked labels; `storage.py` owns durable state; `service.py` owns candidates, feedback, partitions, review, status and events; `training.py` owns retraining, calibration, metrics and artifacts; `registry.py` owns lifecycle/activation; `orchestration.py` owns snapshots and worker isolation. Classification locks preprocessing, vectorizer, weights, thresholds, category order and model version as one bundle.

## Data and configuration

`learning/data/` contains verified copies of the immutable 348-record training and 87-record held-out academic partitions. Fixed SHA-256 values and category order are checked at startup. They are never written; held-out records are evaluation-only.

Runtime state defaults to `runtime/learning/`, which is ignored. Schema-versioned JSON uses same-directory atomic replacement, file/directory `fsync`, a backup, locking, strict validation, stable IDs and fingerprints. Corruption raises an error rather than creating empty state. Logical collections cover raw, training/evaluation, rejected/pending feedback, reservations, snapshots/jobs, events and models.

Defaults are: disabled; 15 new training examples; 24-hour attempt interval; 3 voters; inclusive 0.70 positive/0.30 negative consensus; 5 resolved labels; 0.75 uncertainty; 10% exploration; 30-day rejection cooldown; deterministic 80/20 feedback allocation; 850 features; one worker; automatic promotion; two previous deployments.

Environment variables use `ML_LEARNING_`: `ENABLED`, `RETRAINING_EXAMPLES`, `INTERVAL_HOURS`, `MIN_VOTERS`, `POSITIVE_CONSENSUS`, `NEGATIVE_CONSENSUS`, `MIN_RESOLVED_LABELS`, `MIN_UNCERTAINTY`, `EXPLORATION`, `REJECTED_COOLDOWN_DAYS`, `TRAIN_ALLOCATION`, `EVAL_ALLOCATION`, `MAX_FEATURES`, `MAX_TRAINING_JOBS`, `AUTO_PROMOTION`, `PREVIOUS_MODELS`, `RESERVATION_TTL_MINUTES`, `CONFIRMED_TTL_DAYS`, `MAX_FEEDBACK_BYTES`, `WORKER_RETRIES`, `FAILED_CANDIDATES`, `CALIBRATION_FOLDS`, `MINIMUM_PRECISION`, `PROMOTION_F2_GAIN`, `MAX_PRECISION_REGRESSION`, `MAX_CATEGORY_F2_REGRESSION`, `HISTORICAL_F2_REGRESSION`, `MIN_PROMOTION_EXAMPLES`, `MIN_PROMOTION_LABELS`, `STATE_DIR`, `SOURCE_DATA`, and `MANAGEMENT_TOKEN`. Invalid combinations fail startup. A blank management token disables management operations.

## Selection, feedback and partitions

For probability `p` and threshold `t`, uncertainty is `p/t` below the boundary and `(1-p)/(1-t)` otherwise. Limiting one-sided formulas handle thresholds within `1e-12` of zero/one. Overall uncertainty is the category maximum. Abstentions have no fabricated probability.

Selection only considers frontend-supplied posted internships. It excludes original/accepted data, active normalized-title reservations, rejection cooldowns and duplicate normalized titles. Normal selection takes maximum uncertainty at/above 0.75 with deterministic ties; exploration samples the eligible pool; abstentions use `zero_feature`. Pending reservations expire in 30 minutes. Confirmation binds a unique poll and extends expiry to seven days. Completion, cancellation, expiration and restart recovery release candidates appropriately.

Per-category agreement is not rounded: `>=0.70` is 1, `<=0.30` is 0 and the middle is unresolved. Categories train only on resolved rows. Fewer than three voters is rejected/audited; fewer than five resolved labels is pending. No-positive feedback is pending unless None reaches positive consensus. Fully negative examples with explicit None consensus are accepted.

The frontend must remove invalid/duplicate ballots and any ballot combining None with a category. Aggregate validation independently bounds every option by valid voters but permits category totals above voter count. IDs are idempotent: identical retries return committed results; conflicting IDs/polls fail. Success is returned only after persistence. Original evidence and review overrides are separate.

The first exact normalized-title group receives a persisted SHA-256 bucket: below 0.80 training, otherwise evaluation. Feedback groups never cross partitions; titles in either original partition are ineligible. Evaluation records do not increment retraining.

## Training and evaluation

Automatic attempts snapshot cumulative original training plus all eligible feedback after 15 new training rows and the cooldown. Evaluation references, active version, configuration, new rows and fingerprints freeze with it. The counter advances on attempt creation, so rejection requires 15 additional rows. Later feedback counts toward the next cycle. Crashes retain snapshots and have one bounded retry; restart records interruption. Manual training bypasses count/cooldown, not validation/evaluation.

One worker process opens no socket. TF-IDF is refit only on candidate training titles with word unigrams/bigrams and up to 850 features. Nine masked L2 objectives use the migrated academic deterministic full-batch gradient-descent learner with learning rate `0.1`, L2 strength `0.001`, 50,000 iterations, tolerance `1e-6`, two convergence checks, and seed metadata 69. Five-fold group-aware out-of-fold calibration refits TF-IDF in each fold, invokes the same custom learner, and maximizes F2 subject to default precision 0.05. Evaluation/held-out data never calibrate thresholds. See [`custom_logistic_learner.md`](custom_logistic_learner.md) for provenance, formulation, parity, and performance.

Reports compare current/candidate on identical historical held-out and feedback-evaluation rows. Masked macro/micro precision, recall, F1/F2, per-category metrics/support, Hamming, fully-resolved exact match, latency, distribution, abstention and support counts are reported.

Promotion fails closed. Defaults require 20 evaluation examples and 100 resolved labels, macro F2 gain `>=0.01`, macro precision loss `<=0.01`, no supported category F2 loss over `0.05`, historical macro F2 loss `<=0.03`, artifact integrity and healthy inference. Insufficient support is explicit; no statistical certainty is claimed.

Activation verifies a complete bundle, swaps it atomically, health-checks inference, then commits registry state. Failure restores the previous tuple and records `activation_failed`. Rollback uses the same path. Active plus two previous deployments and three failed bundles are retained; reports remain. Academic production artifacts are never deleted.

Disabling prevents new reservations, automatic training and automatic promotion. Confirmed feedback remains ingestible. An active worker finishes, but cannot auto-promote while disabled. Activation is never interrupted mid-swap.

## Management and limitations

Use `python -m ml.learning.cli` with `status`, `validate`, `models`, `train`, `promote VERSION`, `rollback VERSION`, `review ID ACTION`, or `backup-verify`. State-changing CLI commands require matching `ML_LEARNING_MANAGEMENT_TOKEN` and `ML_LEARNING_CLI_TOKEN`. Run tests with `../.venv/bin/python -m pytest -q tests` from `ml/` (TCP tests need loopback permission).

Limitations: authorization is a shared secret; the JSON store is single-process, not multi-host; title grouping is deliberately conservative and embedding-free; promotion waits for its support gate; a process death between in-memory swap and registry commit relies on the persisted prior active reference at restart.

