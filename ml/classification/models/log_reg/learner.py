"""Academic full-batch Logistic Regression learner with masked-label support.

The fully resolved path is a direct migration of
``final_project/src/models/logistic_regression.py`` (SHA-256
013a7464e6abe3a8fff7c334f868e2879c59b37ef9c89de3aeee70760ca88b3c).
Only label validation and per-category resolved-row masks are added.
"""

from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real
from typing import Self

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.sparse import csr_matrix, issparse
from scipy.special import expit
from sklearn.exceptions import NotFittedError


DEFAULT_OPTIMIZATION_ITERATIONS = 50_000
MAX_OPTIMIZATION_ITERATIONS = 200_000


def _positive_float(value: object, name: str) -> float:
    message = f"{name} must be a finite positive number"
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(message)
    try:
        converted = float(value)
    except OverflowError as error:
        raise ValueError(message) from error
    if not isfinite(converted) or converted <= 0:
        raise ValueError(message)
    return converted


@dataclass(frozen=True, slots=True)
class LogisticRegressionTrainingConfig:
    learning_rate: float = 0.1
    l2_strength: float = 0.001
    max_iter: int = DEFAULT_OPTIMIZATION_ITERATIONS
    tol: float = 1e-6
    consecutive_checks: int = 2
    random_state: int | None = 69

    def __post_init__(self) -> None:
        for name in ("learning_rate", "tol"):
            object.__setattr__(self, name, _positive_float(getattr(self, name), name))
        l2 = self.l2_strength
        if isinstance(l2, bool) or not isinstance(l2, Real) or l2 < 0:
            raise ValueError("l2_strength must be finite and nonnegative")
        object.__setattr__(self, "l2_strength", _positive_float(l2, "l2_strength") if l2 else 0.0)
        for name, minimum in (("max_iter", 1), ("consecutive_checks", 2), ("random_state", 0)):
            value = getattr(self, name)
            if name == "random_state" and value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
                raise ValueError(f"{name} must be an integer >= {minimum}")
            object.__setattr__(self, name, int(value))
        if self.max_iter > MAX_OPTIMIZATION_ITERATIONS:
            raise ValueError(f"max_iter must not exceed {MAX_OPTIMIZATION_ITERATIONS}")


@dataclass(frozen=True, slots=True)
class CategoryOptimization:
    loss_history: tuple[float, ...]
    n_iter: int
    converged: bool
    termination_reason: str
    final_gradient_norm: float
    final_update_norm: float
    resolved_count: int
    positive_count: int

    @property
    def initial_loss(self) -> float:
        return self.loss_history[0]

    @property
    def final_loss(self) -> float:
        return self.loss_history[-1]


@dataclass(frozen=True, slots=True)
class LearnerState:
    weights: NDArray[np.float64]
    bias: NDArray[np.float64]
    constant_mask: NDArray[np.bool_]
    constant_values: NDArray[np.float64]
    diagnostics: tuple[CategoryOptimization, ...]


def _finite(name: str, *arrays) -> None:
    if not all(np.isfinite(array).all() for array in arrays):
        raise FloatingPointError(f"Non-finite Logistic Regression {name}")


def _features(X, *, expected_features: int | None = None, allow_empty: bool = False):
    if not isinstance(X, np.ndarray) and not issparse(X):
        raise TypeError("features must be a NumPy array or SciPy sparse matrix")
    if X.ndim != 2 or X.shape[1] < 1:
        raise ValueError("features must be two-dimensional with at least one column")
    if expected_features is not None and X.shape[1] != expected_features:
        raise ValueError(f"expected {expected_features} feature columns, received {X.shape[1]}")
    if not allow_empty and X.shape[0] == 0:
        raise ValueError("features must contain at least one row")
    if X.dtype.kind not in "iuf":
        raise TypeError("features must contain real numeric values")
    value = csr_matrix(X) if issparse(X) and not isinstance(X, csr_matrix) else X
    values = value.data if isinstance(value, csr_matrix) else value
    if not np.isfinite(values).all():
        raise ValueError("features must contain only finite values")
    return value


def validate_masked_labels(labels: ArrayLike, *, expected_records: int) -> NDArray[np.float64]:
    values = np.asarray(labels)
    if values.ndim != 2 or values.shape[0] != expected_records or values.shape[1] < 1:
        raise ValueError("labels must have shape (n_records, n_categories)")
    if values.dtype.kind not in "biuf":
        raise TypeError("labels must contain numeric or boolean values")
    converted = values.astype(np.float64, copy=False)
    if np.isinf(converted).any() or not np.all(np.isnan(converted) | (converted == 0) | (converted == 1)):
        raise ValueError("labels must contain only 0, 1, or NaN")
    if np.any(np.all(np.isnan(converted), axis=0)):
        raise ValueError("every category must contain at least one resolved label")
    return converted


def _float_features(X):
    with np.errstate(over="raise", invalid="raise"):
        if isinstance(X, csr_matrix) and not X.has_canonical_format:
            X = X.astype(np.float64, copy=True)
            X.sum_duplicates()
        else:
            X = X.astype(np.float64, copy=False)
    _finite("features", X.data if isinstance(X, csr_matrix) else X)
    return X


def loss_and_gradient(
    X, labels: ArrayLike, weights: NDArray[np.float64], bias: NDArray[np.float64],
    *, l2_strength: float = 0.001,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Evaluate category losses/gradients using only each category's resolved rows."""
    features = _float_features(_features(X))
    targets = validate_masked_labels(labels, expected_records=features.shape[0])
    categories = targets.shape[1]
    weights = np.asarray(weights, dtype=np.float64)
    bias = np.asarray(bias, dtype=np.float64)
    if weights.shape != (features.shape[1], categories) or bias.shape != (categories,):
        raise ValueError("weights or bias have incompatible shapes")
    if isinstance(l2_strength, bool) or not isinstance(l2_strength, Real):
        raise ValueError("l2_strength must be finite and nonnegative")
    l2 = float(l2_strength)
    if not isfinite(l2) or l2 < 0:
        raise ValueError("l2_strength must be finite and nonnegative")
    return _loss_and_gradient(features, targets, np.isfinite(targets), weights, bias, l2)


def _loss_and_gradient(X, labels, resolved, weights, bias, l2):
    """Original objective, extended with category-specific resolved denominators."""
    logits = X @ weights + bias
    _finite("logits", logits)
    fully_resolved = bool(resolved.all())
    if fully_resolved:
        signed_targets = 2.0 * labels - 1.0
        margins = signed_targets * logits
        rows = X.shape[0]
        loss = (np.logaddexp(0, -margins) / rows).sum(axis=0)
        residual = -signed_targets * expit(-margins) / rows
    else:
        counts = resolved.sum(axis=0).astype(np.float64)
        if np.any(counts == 0):
            raise ValueError("every optimized category must contain a resolved label")
        signed_targets = np.where(resolved, 2.0 * labels - 1.0, 1.0)
        margins = signed_targets * logits
        loss = (np.where(resolved, np.logaddexp(0, -margins), 0.0) / counts).sum(axis=0)
        residual = np.where(resolved, -signed_targets * expit(-margins) / counts, 0.0)
    weight_gradient = X.T @ residual
    bias_gradient = residual.sum(axis=0)
    if l2:
        scaled = weights * np.sqrt(l2) / np.sqrt(2.0)
        loss += np.einsum("ij,ij->j", scaled, scaled)
        weight_gradient += l2 * weights
    _finite("losses and gradients", loss, weight_gradient, bias_gradient)
    return loss, np.asarray(weight_gradient), np.asarray(bias_gradient)


def _parameter_norm(weights, bias):
    return np.maximum(np.abs(weights).max(axis=0), np.abs(bias))


def _optimize(X, labels, settings, *, require_two_classes: bool) -> LearnerState:
    resolved = np.isfinite(labels)
    counts = resolved.sum(axis=0)
    positives = np.where(resolved, labels, 0.0).sum(axis=0)
    constants = (positives == 0) | (positives == counts)
    if require_two_classes and np.any(constants):
        indexes = ", ".join(str(index) for index in np.flatnonzero(constants))
        raise ValueError(f"categories lack resolved positive and negative support: {indexes}")
    values = (positives == counts).astype(np.float64)
    categories = labels.shape[1]
    weights = np.zeros((X.shape[1], categories), dtype=np.float64)
    bias = np.zeros(categories, dtype=np.float64)
    diagnostics: list[CategoryOptimization | None] = [
        CategoryOptimization((0.0,), 0, True, "single_class", 0.0, 0.0, int(counts[index]), int(positives[index]))
        if constant else None for index, constant in enumerate(constants)
    ]
    active = np.flatnonzero(~constants)
    if not active.size:
        return LearnerState(weights, bias, constants, values, tuple(diagnostics))

    histories = [[] for _ in range(categories)]
    streak = np.zeros(categories, dtype=np.intp)
    with np.errstate(over="raise", invalid="raise", under="ignore"):
        loss, weight_gradient, bias_gradient = _loss_and_gradient(
            X, labels[:, active], resolved[:, active], weights[:, active], bias[active], settings.l2_strength,
        )
        for category, initial in zip(active, loss, strict=True):
            histories[category].append(float(initial))
        for iteration in range(1, settings.max_iter + 1):
            weight_update = -settings.learning_rate * weight_gradient
            bias_update = -settings.learning_rate * bias_gradient
            _finite("parameter updates", weight_update, bias_update)
            weights[:, active] += weight_update
            bias[active] += bias_update
            _finite("weights and biases", weights[:, active], bias[active])

            update_norm = _parameter_norm(weight_update, bias_update)
            next_loss, weight_gradient, bias_gradient = _loss_and_gradient(
                X, labels[:, active], resolved[:, active], weights[:, active], bias[active], settings.l2_strength,
            )
            relative = np.abs(next_loss - loss) / np.maximum(1.0, np.abs(loss))
            meets_tolerance = (relative <= settings.tol) & (update_norm <= settings.tol)
            streak[active] = np.where(meets_tolerance, streak[active] + 1, 0)
            converged = streak[active] >= settings.consecutive_checks
            finished = converged | (iteration == settings.max_iter)
            gradient_norm = _parameter_norm(weight_gradient, bias_gradient)
            for position, category in enumerate(active):
                history = histories[category]
                history.append(float(next_loss[position]))
                if finished[position]:
                    done = bool(converged[position])
                    diagnostics[category] = CategoryOptimization(
                        tuple(history), iteration, done,
                        "converged" if done else "iteration_limit",
                        float(gradient_norm[position]), float(update_norm[position]),
                        int(counts[category]), int(positives[category]),
                    )
            remaining = ~finished
            active = active[remaining]
            if not active.size:
                break
            loss = next_loss[remaining]
            weight_gradient = weight_gradient[:, remaining]
            bias_gradient = bias_gradient[remaining]
    return LearnerState(weights, bias, constants, values, tuple(diagnostics))


class CustomLogisticRegressionLearner:
    """Deterministic academic one-vs-rest learner, independent of service layers."""

    implementation = "academic_full_batch_gradient_descent_v1_masked"

    def __init__(
        self, *, config: LogisticRegressionTrainingConfig = LogisticRegressionTrainingConfig()
    ) -> None:
        if not isinstance(config, LogisticRegressionTrainingConfig):
            raise TypeError("config must be LogisticRegressionTrainingConfig")
        self._config = config
        self._state: LearnerState | None = None

    @property
    def config(self) -> LogisticRegressionTrainingConfig:
        return self._config

    @property
    def state(self) -> LearnerState:
        if self._state is None:
            raise NotFittedError("Custom Logistic Regression is not fitted")
        return self._state

    def fit(self, X, labels: ArrayLike, *, require_two_classes: bool = False) -> Self:
        self._state = None
        features = _float_features(_features(X))
        targets = validate_masked_labels(labels, expected_records=features.shape[0])
        self._state = _optimize(features, targets, self.config, require_two_classes=require_two_classes)
        return self

    def predict_probabilities(self, X) -> NDArray[np.float64]:
        state = self.state
        features = _float_features(_features(X, expected_features=state.weights.shape[0], allow_empty=True))
        with np.errstate(over="raise", invalid="raise", under="ignore"):
            logits = features @ state.weights + state.bias
            _finite("prediction logits", logits)
            scores = expit(logits)
        scores[:, state.constant_mask] = state.constant_values[state.constant_mask]
        _finite("scores", scores)
        return np.asarray(scores, dtype=np.float64)

