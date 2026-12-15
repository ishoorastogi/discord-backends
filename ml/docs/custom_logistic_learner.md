# Academic Logistic Regression learner

## Provenance and authority

Future continuous-learning candidates use `classification/models/log_reg/learner.py`. Its fully resolved optimization path was migrated from the read-only academic source:

`/Users/ishan/Desktop/ml/ml-homework/final_project/src/models/logistic_regression.py`

The audited source SHA-256 is `013a7464e6abe3a8fff7c334f868e2879c59b37ef9c89de3aeee70760ca88b3c`. The frozen optimized `hyperparameters.json` SHA-256 is `9f2eacaf7a02948926f542690f416be1a2523f1f4849eed1153bc3d87fb12e69`.

The migrated learner is independent of TCP, Discord, persistence, orchestration, evaluation, and registry code. Production inference continues to use the existing immutable parameter-based classifier, so the deployed academic artifact requires no regeneration.

## Mathematical formulation

For each one-versus-rest category, labels are converted to signed targets `s = 2y - 1`. With `z = Xw + b` and `n` resolved rows, the data loss is:

```text
(1/n) Σ logaddexp(0, -sᵢ zᵢ)
```

The full objective adds `(λ/2)||w||²`. Bias is not regularized. Gradients are:

```text
∂L/∂w = Xᵀ[-s · sigmoid(-s z) / n] + λw
∂L/∂b = Σ[-s · sigmoid(-s z) / n]
```

Weights and biases start at zero. Deterministic full-batch gradient descent applies `parameter -= 0.1 · gradient`. Loss uses `logaddexp` and probabilities use SciPy `expit`; finite checks guard features, logits, losses, gradients, updates, parameters, and predictions.

Frozen settings are L2 `0.001`, learning rate `0.1`, maximum `50,000` updates, tolerance `1e-6`, two consecutive convergence checks, and seed metadata `69`. Convergence requires both relative loss change and update infinity norm to be at most the tolerance for two consecutive checks. Categories freeze independently. Reaching the ceiling records `iteration_limit`; single-class categories use an explicit constant state.

## Masked labels

`NaN` represents an unresolved category label. Each category has its own resolved mask and denominator. An unresolved row contributes zero loss and zero residual for that category, and is not included in `n`. L2 remains unchanged because it applies to parameters, not examples.

When every label is resolved, the implementation takes the original row-averaged code path. Thus the extension does not alter the original computation order. Final candidate fitting requires both positive and negative resolved support for every category. Cross-validation may represent a single-class fold explicitly as a constant predictor, matching the academic learner's behavior.

## Training integration and artifacts

The same learner is used once per group-aware calibration fold and once for the final candidate. There is no scikit-learn Logistic Regression fallback. Scikit-learn remains responsible only for TF-IDF and `GroupKFold`.

Candidate `model.joblib` retains the inference-compatible weights `(features, categories)`, biases, constant masks/values, thresholds, and full category optimization diagnostics. Metadata records the learner identifier `academic_full_batch_gradient_descent_v1_masked`, exact settings, initialization, per-category support, iteration/convergence summaries, fold diagnostics, and phase timings. Registry validation requires that learner identifier for managed candidates.

## Numerical parity

Two controlled comparisons were performed:

- Same-runtime synthetic comparison against the academic source: maximum differences in weights, biases, probabilities, and loss trajectories were exactly `0.0`.
- Frozen 348×850 academic feature matrix against the deployed academic state: maximum weight difference `6.66e-16`, bias difference `1.11e-16`, and probability difference `3.33e-16`. All nine iteration counts, convergence states, termination reasons, and complete loss trajectories matched within absolute tolerance `1e-12`.

The `1e-12` tolerance is intentionally much larger than the observed machine-epsilon-scale differences while still several orders tighter than the `1e-6` convergence tolerance. Differences arise from the supported NumPy runtime rather than a formulation change.

Original full-fit iteration counts were `37690, 36145, 37833, 42273, 38793, 39316, 40866, 39959, 40530`; all converged. Every initial loss was approximately `0.6931471805599426`.

## Masked-label verification

Automated tests establish that:

- fully resolved frozen training reproduces the academic artifact;
- masked loss/gradients equal explicit resolved-subset computations;
- masked multi-category fitting equals independently filtered fitting;
- categories use different resolved subsets and denominators;
- L2 adds exactly `(λ/2)||w||²` and `λw`, without changing bias gradients;
- central-difference numerical gradients agree within `1e-9`;
- large logits remain finite; and
- missing or inadequate support fails explicitly where required.

## Measured performance

An isolated 349-record cycle included one feedback record whose `machine_learning_ai` label was unresolved:

| Phase | Time |
|---|---:|
| Five-fold calibration, including fold TF-IDF and training | 48.03 s |
| Final TF-IDF fit | 0.003 s |
| Final custom learner fit | 11.67 s |
| Total candidate worker call | 60.02 s |
| Evaluation | 0.27 s |

Peak measured process RSS was about 161.7 MiB. Final per-category iterations ranged from 36,142 to 42,318 and every category converged. The unresolved category used 348 rows; the other categories used 349, confirming category-specific masking.

The previous L-BFGS fixture took about 0.69 s for its complete candidate training call. The custom cycle is roughly 87× slower because it deliberately performs tens of thousands of full-batch updates for every fold and the final model. No optimizer substitution or mathematical shortcut was made.

## Limitations

- Full loss histories increase candidate artifact size and worker memory.
- Training time grows with calibration folds and resolved rows.
- The seed is provenance metadata because zero initialization and full-batch updates are deterministic.
- The immutable academic training/held-out title overlap remains documented separately and was not altered.

