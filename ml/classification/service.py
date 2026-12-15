from collections.abc import Sequence
from threading import RLock

from ml.classification.contracts import InternshipRecord
from ml.classification.models.contracts import ClassificationModel
from ml.classification.results.builder import build_results
from ml.classification.results.contracts import ClassificationBatch
from ml.classification.tf_idf.contracts import FeatureTransformer
from ml.classification.txt_processor.contracts import TextProcessor


class InternshipClassificationService:
    """Coordinates replaceable inference components without transport concerns.

    Invalid batches fail as a whole before inference; records are never dropped.
    Only the ordered role strings cross the text-processing boundary.
    """

    def __init__(
        self,
        text_processor: TextProcessor,
        feature_transformer: FeatureTransformer,
        model: ClassificationModel,
        *,
        max_batch_size: int | None = None,
        model_version: str = "unknown",
    ) -> None:
        self._text_processor = text_processor
        self._feature_transformer = feature_transformer
        self._model = model
        self._max_batch_size = max_batch_size
        self._model_version = model_version
        self._pipeline_lock = RLock()

    @property
    def model_version(self) -> str:
        with self._pipeline_lock:
            return self._model_version

    def pipeline_snapshot(self):
        with self._pipeline_lock:
            return (
                self._text_processor, self._feature_transformer,
                self._model, self._model_version,
            )

    def replace_pipeline(self, text_processor, feature_transformer, model, model_version: str) -> None:
        """Atomically replace the complete inference bundle."""
        if not isinstance(model_version, str) or not model_version:
            raise ValueError("model_version must be a nonempty string")
        with self._pipeline_lock:
            self._text_processor = text_processor
            self._feature_transformer = feature_transformer
            self._model = model
            self._model_version = model_version

    def classify_batch(
        self, internships: Sequence[InternshipRecord], /
    ) -> ClassificationBatch:
        if (
            isinstance(internships, (str, bytes, bytearray))
            or not isinstance(internships, Sequence)
        ):
            raise TypeError("internships must be a sequence of InternshipRecord values")
        if self._max_batch_size is not None and len(internships) > self._max_batch_size:
            raise ValueError(f"batch exceeds configured limit of {self._max_batch_size}")
        for index, record in enumerate(internships):
            if not isinstance(record, InternshipRecord):
                raise TypeError(f"internship at index {index} must be an InternshipRecord")

        roles = tuple(record.role for record in internships)
        with self._pipeline_lock:
            normalized = self._text_processor.normalize_batch(roles)
            if len(normalized) != len(internships):
                raise ValueError("text processor returned a misaligned batch")
            features = self._feature_transformer.transform_batch(normalized)
            if features.shape[0] != len(internships):
                raise ValueError("feature transformer returned a misaligned batch")
            predictions = self._model.predict_batch(features)
            model_version = self._model_version
        return build_results(
            tuple(record.id for record in internships),
            predictions,
            model_version=model_version,
        )

    def classify_one(self, internship: InternshipRecord, /):
        return self.classify_batch((internship,))[0]
