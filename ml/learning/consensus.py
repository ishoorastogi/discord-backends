"""Aggregate-vote validation and masked-label consensus."""

from dataclasses import dataclass

from ml.classification.models.categories import CATEGORIES
from ml.learning.config import LearningConfig


@dataclass(frozen=True, slots=True)
class ConsensusResult:
    labels: dict[str, int | None]
    agreement: dict[str, float]
    resolved_count: int
    positive_count: int
    none_agreement: float
    state: str
    reasons: tuple[str, ...]


def resolve_consensus(
    *, valid_voters: int, category_votes: dict[str, int], none_votes: int,
    config: LearningConfig,
) -> ConsensusResult:
    if type(valid_voters) is not int or valid_voters < 0:
        raise ValueError("valid voters must be a nonnegative integer")
    if set(category_votes) != set(CATEGORIES):
        raise ValueError("category votes must contain every supported category exactly once")
    for category, count in category_votes.items():
        if type(count) is not int or not 0 <= count <= valid_voters:
            raise ValueError(f"invalid vote count for {category}")
    if type(none_votes) is not int or not 0 <= none_votes <= valid_voters:
        raise ValueError("invalid None of the Above vote count")
    divisor = valid_voters or 1
    agreement = {category: category_votes[category] / divisor for category in CATEGORIES}
    labels = {
        category: 1 if value >= config.positive_consensus else 0 if value <= config.negative_consensus else None
        for category, value in agreement.items()
    }
    resolved = sum(value is not None for value in labels.values())
    positives = sum(value == 1 for value in labels.values())
    none_agreement = none_votes / divisor
    reasons: list[str] = []
    state = "accepted"
    if valid_voters < config.minimum_valid_voters:
        state, reasons = "rejected", ["insufficient_participation"]
    elif resolved < config.minimum_resolved_labels:
        state, reasons = "pending_review", ["insufficient_resolved_labels"]
    elif positives == 0 and none_agreement < config.positive_consensus:
        state, reasons = "pending_review", ["all_negative_requires_none_consensus"]
    return ConsensusResult(labels, agreement, resolved, positives, none_agreement, state, tuple(reasons))

