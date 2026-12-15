from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import TypeAlias

from ml.learning.uncertainty import category_uncertainties, maximum_uncertainty


class PredictionStatus(str, Enum):
    CLASSIFIED = "classified"
    NO_CATEGORIES = "no_categories"
    ZERO_FEATURE_ABSTENTION = "zero_feature_abstention"


@dataclass(frozen=True, slots=True)
class ModelPrediction:
    """A model result whose category-aligned values retain their ordering."""

    categories: tuple[str, ...]
    scores: tuple[float, ...]
    thresholds: tuple[float, ...]
    decisions: tuple[bool, ...]
    zero_feature_abstention: bool = False

    def __post_init__(self) -> None:
        value_count = len(self.categories)
        if not (
            len(self.scores)
            == len(self.thresholds)
            == len(self.decisions)
            == value_count
        ):
            raise ValueError("category-aligned prediction values must have equal lengths")
        if len(set(self.categories)) != value_count:
            raise ValueError("prediction categories must be unique")
        if any(not isfinite(value) or not 0.0 <= value <= 1.0 for value in self.scores):
            raise ValueError("prediction scores must be finite values in [0, 1]")
        if any(not isfinite(value) or not 0.0 <= value <= 1.0 for value in self.thresholds):
            raise ValueError("prediction thresholds must be finite values in [0, 1]")
        if self.zero_feature_abstention and any(self.decisions):
            raise ValueError("an abstaining prediction cannot contain positive decisions")

    @property
    def selected_categories(self) -> tuple[str, ...]:
        return tuple(
            category
            for category, selected in zip(self.categories, self.decisions, strict=True)
            if selected
        )

    @property
    def status(self) -> PredictionStatus:
        if self.zero_feature_abstention:
            return PredictionStatus.ZERO_FEATURE_ABSTENTION
        if self.selected_categories:
            return PredictionStatus.CLASSIFIED
        return PredictionStatus.NO_CATEGORIES

    @property
    def uncertainties(self) -> tuple[float, ...] | None:
        if self.zero_feature_abstention:
            return None
        return category_uncertainties(self.scores, self.thresholds)

    @property
    def overall_uncertainty(self) -> float | None:
        values = self.uncertainties
        return None if values is None else maximum_uncertainty(values)


PredictionBatch: TypeAlias = tuple[ModelPrediction, ...]


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    id: str
    prediction: ModelPrediction
    model_version: str = "unknown"


ClassificationBatch: TypeAlias = tuple[ClassificationResult, ...]
