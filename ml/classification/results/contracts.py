from dataclasses import dataclass
from enum import Enum
from typing import TypeAlias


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


PredictionBatch: TypeAlias = tuple[ModelPrediction, ...]


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    id: str
    prediction: ModelPrediction


ClassificationBatch: TypeAlias = tuple[ClassificationResult, ...]
