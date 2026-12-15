"""Replaceable decision-boundary uncertainty calculations."""

from collections.abc import Sequence
from math import isfinite


_EPSILON = 1e-12


def boundary_uncertainty(probability: float, threshold: float) -> float:
    """Return normalized proximity to a classification decision boundary.

    Degenerate thresholds are handled by their one-sided limiting value.  This
    keeps the result finite without pretending an abstention has a probability.
    """
    if isinstance(probability, bool) or not isinstance(probability, (int, float)):
        raise TypeError("probability must be a real number")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise TypeError("threshold must be a real number")
    probability = float(probability)
    threshold = float(threshold)
    if not isfinite(probability) or not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be finite and in [0, 1]")
    if not isfinite(threshold) or not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be finite and in [0, 1]")
    if threshold <= _EPSILON:
        value = 1.0 - probability
    elif threshold >= 1.0 - _EPSILON:
        value = probability
    elif probability < threshold:
        value = probability / threshold
    else:
        value = (1.0 - probability) / (1.0 - threshold)
    return min(1.0, max(0.0, float(value)))


def category_uncertainties(
    probabilities: Sequence[float], thresholds: Sequence[float]
) -> tuple[float, ...]:
    if len(probabilities) != len(thresholds):
        raise ValueError("probabilities and thresholds must have equal lengths")
    return tuple(
        boundary_uncertainty(probability, threshold)
        for probability, threshold in zip(probabilities, thresholds, strict=True)
    )


def maximum_uncertainty(values: Sequence[float]) -> float:
    """Default replaceable internship-level uncertainty aggregation."""
    if not values:
        raise ValueError("at least one category uncertainty is required")
    checked = tuple(float(value) for value in values)
    if any(not isfinite(value) or not 0.0 <= value <= 1.0 for value in checked):
        raise ValueError("uncertainties must be finite and in [0, 1]")
    return max(checked)

