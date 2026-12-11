from typing import Protocol, runtime_checkable

from ml.classification.results.contracts import ModelPrediction, PredictionBatch
from ml.classification.tf_idf.contracts import FeatureMatrix


@runtime_checkable
class ClassificationModel(Protocol):
    """Predicts categories from an opaque feature-matrix contract."""

    def predict_batch(self, features: FeatureMatrix, /) -> PredictionBatch: ...

    def predict_one(self, features: FeatureMatrix, /) -> ModelPrediction: ...
