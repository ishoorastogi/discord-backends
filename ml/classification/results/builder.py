from collections.abc import Sequence

from ml.classification.results.contracts import (
    ClassificationBatch,
    ClassificationResult,
    PredictionBatch,
)


def build_results(
    ids: Sequence[str], predictions: PredictionBatch, *, model_version: str = "unknown"
) -> ClassificationBatch:
    """Align IDs and model predictions without transport-specific serialization."""
    if len(ids) != len(predictions):
        raise ValueError("prediction count must match internship count")
    return tuple(
        ClassificationResult(identifier, prediction, model_version)
        for identifier, prediction in zip(ids, predictions, strict=True)
    )
