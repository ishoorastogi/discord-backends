from ml.classification.contracts import ClassificationService, InternshipRecord
from ml.routing.contracts import RequestError, Response
from ml.routing.execution import InferenceExecutor


_FIELDS = {
    "id",
    "company",
    "role",
    "location",
    "locations",
    "applicationUrl",
    "datePosted",
}


class InternshipHandler:
    def __init__(
        self,
        service: ClassificationService,
        executor: InferenceExecutor,
        *,
        max_batch_size: int,
    ) -> None:
        self._service = service
        self._executor = executor
        self._max_batch_size = max_batch_size

    @staticmethod
    def _record(value: object, index: int) -> InternshipRecord:
        if type(value) is not dict or set(value) != _FIELDS:
            raise RequestError(
                "INVALID_INTERNSHIP",
                "Invalid internship record.",
                record_index=index,
            )
        try:
            return InternshipRecord(**value)
        except (TypeError, ValueError):
            raise RequestError(
                "INVALID_INTERNSHIP",
                "Invalid internship record.",
                record_index=index,
            ) from None

    async def handle(self, data: object, /) -> Response:
        if type(data) is not list:
            raise RequestError("INVALID_INTERNSHIP", "Internship data must be an array.")
        if len(data) > self._max_batch_size:
            raise RequestError(
                "OVERSIZED_BATCH",
                f"Internship batch exceeds the limit of {self._max_batch_size}.",
            )
        records = tuple(self._record(value, index) for index, value in enumerate(data))
        results = await self._executor.run(lambda: self._service.classify_batch(records))
        serialized = []
        for result in results:
            prediction = result.prediction
            item = {
                "id": result.id,
                "status": prediction.status.value,
                "categories": list(prediction.selected_categories),
                "modelVersion": result.model_version,
            }
            if prediction.zero_feature_abstention:
                item["learningMetadata"] = {"zeroFeatureAbstention": True}
            else:
                uncertainties = prediction.uncertainties
                item["probabilities"] = dict(zip(prediction.categories, prediction.scores, strict=True))
                item["uncertainty"] = dict(zip(prediction.categories, uncertainties, strict=True))
                item["overallUncertainty"] = prediction.overall_uncertainty
            serialized.append(item)
        return {
            "tag": "internship",
            "success": True,
            "data": serialized,
        }
