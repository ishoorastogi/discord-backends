import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix
from scipy.special import expit

from ml.classification.models.validation import validate_features, zero_feature_rows
from ml.classification.results.contracts import ModelPrediction, PredictionBatch


class LogisticRegressionClassifier:
    """Immutable one-vs-rest inference over verified persisted parameters."""

    def __init__(
        self,
        *,
        categories: tuple[str, ...],
        thresholds: NDArray[np.float64],
        weights: NDArray[np.float64],
        bias: NDArray[np.float64],
        constant_mask: NDArray[np.bool_],
        constant_values: NDArray[np.float64],
    ) -> None:
        category_count = len(categories)
        if weights.ndim != 2 or weights.shape[1] != category_count:
            raise ValueError("weights must have shape (features, categories)")
        expected_vector = (category_count,)
        for name, value in (
            ("thresholds", thresholds),
            ("bias", bias),
            ("constant_mask", constant_mask),
            ("constant_values", constant_values),
        ):
            if value.shape != expected_vector:
                raise ValueError(f"{name} must contain one value per category")
        if not np.isfinite(weights).all() or not np.isfinite(bias).all():
            raise ValueError("model parameters must be finite")
        if not np.isfinite(thresholds).all() or np.any((thresholds < 0) | (thresholds > 1)):
            raise ValueError("thresholds must be finite values in [0, 1]")
        if not np.isin(constant_values, (0, 1)).all():
            raise ValueError("constant category values must be binary")

        self._categories = tuple(categories)
        self._thresholds = np.array(thresholds, dtype=np.float64, copy=True)
        self._weights = np.array(weights, dtype=np.float64, copy=True)
        self._bias = np.array(bias, dtype=np.float64, copy=True)
        self._constant_mask = np.array(constant_mask, dtype=np.bool_, copy=True)
        self._constant_values = np.array(constant_values, dtype=np.float64, copy=True)
        for array in (
            self._thresholds,
            self._weights,
            self._bias,
            self._constant_mask,
            self._constant_values,
        ):
            array.flags.writeable = False

    @property
    def categories(self) -> tuple[str, ...]:
        return self._categories

    @property
    def feature_count(self) -> int:
        return self._weights.shape[0]

    @property
    def thresholds(self) -> tuple[float, ...]:
        return tuple(self._thresholds.tolist())

    def _raw_scores(self, features) -> tuple[NDArray[np.float64], NDArray[np.bool_]]:
        validated = validate_features(features, expected_features=self.feature_count)
        abstention = zero_feature_rows(validated)
        with np.errstate(over="raise", invalid="raise", under="ignore"):
            logits = validated.astype(np.float64, copy=False) @ self._weights + self._bias
            scores = expit(logits)
        scores[:, self._constant_mask] = self._constant_values[self._constant_mask]
        if not np.isfinite(scores).all():
            raise FloatingPointError("non-finite Logistic Regression scores")
        if np.any(abstention):
            scores[abstention] = 0.0
        return scores, abstention

    def predict_scores(self, features) -> NDArray[np.float64]:
        return self._raw_scores(features)[0]

    def predict_decisions(self, features) -> NDArray[np.uint8]:
        scores, abstention = self._raw_scores(features)
        decisions = (scores >= self._thresholds).astype(np.uint8)
        decisions[abstention] = 0
        return decisions

    def predict_batch(self, features, /) -> PredictionBatch:
        scores, abstention = self._raw_scores(features)
        decisions = (scores >= self._thresholds).astype(np.uint8)
        decisions[abstention] = 0
        thresholds = self.thresholds
        return tuple(
            ModelPrediction(
                categories=self.categories,
                scores=tuple(float(value) for value in row_scores),
                thresholds=thresholds,
                decisions=tuple(bool(value) for value in row_decisions),
                zero_feature_abstention=bool(row_abstention),
            )
            for row_scores, row_decisions, row_abstention in zip(
                scores, decisions, abstention, strict=True
            )
        )

    def predict_one(self, features, /) -> ModelPrediction:
        if getattr(features, "shape", (None,))[0] != 1:
            raise ValueError("single inference requires a one-row feature matrix")
        return self.predict_batch(features)[0]
