"""TCP-router adapters for the transport-independent learning subsystem."""

from ml.learning.service import LearningError, LearningService
from ml.routing.contracts import RequestError, Response


def _object(data: object) -> dict:
    if type(data) is not dict:
        raise RequestError("INVALID_LEARNING_REQUEST", "Learning operation data must be an object.")
    return data


class LearningHandler:
    def __init__(self, tag: str, learning: LearningService, *, orchestrator=None, registry=None) -> None:
        self.tag, self.learning, self.orchestrator, self.registry = tag, learning, orchestrator, registry

    def _authorize(self, data: dict) -> dict:
        if not self.learning.authorized(data.get("authorization")):
            raise RequestError("UNAUTHORIZED", "Valid management authorization is required.")
        return {key: value for key, value in data.items() if key != "authorization"}

    async def handle(self, data: object, /) -> Response:
        try:
            value = _object(data)
            if self.tag == "learning_candidate":
                if set(value) != {"candidates"}:
                    raise LearningError("INVALID_CANDIDATES", "data must contain exactly candidates")
                result = self.learning.select_candidate(value["candidates"])
            elif self.tag == "learning_candidate_confirm":
                if set(value) != {"reservationId", "pollId"}:
                    raise LearningError("INVALID_CONFIRMATION", "data must contain reservationId and pollId")
                result = self.learning.confirm_candidate(value["reservationId"], value["pollId"])
            elif self.tag == "learning_candidate_cancel":
                if set(value) != {"reservationId"}:
                    raise LearningError("INVALID_CANCELLATION", "data must contain reservationId")
                result = self.learning.cancel_candidate(value["reservationId"])
            elif self.tag == "learning_feedback":
                result = self.learning.submit_feedback(value)
                if self.orchestrator is not None:
                    self.orchestrator.maybe_start()
            elif self.tag == "learning_status":
                if value:
                    raise LearningError("INVALID_STATUS_REQUEST", "status data must be empty")
                result = self.learning.status()
            elif self.tag in {"learning_enable", "learning_disable"}:
                clean = self._authorize(value)
                if clean:
                    raise LearningError("INVALID_MANAGEMENT_REQUEST", "only authorization is accepted")
                result = self.learning.set_enabled(self.tag == "learning_enable")
            elif self.tag == "learning_train":
                clean = self._authorize(value)
                if clean:
                    raise LearningError("INVALID_MANAGEMENT_REQUEST", "only authorization is accepted")
                if self.orchestrator is None:
                    raise LearningError("TRAINING_UNAVAILABLE", "training orchestration is unavailable")
                result = self.orchestrator.request(manual=True)
            elif self.tag == "learning_models":
                if value:
                    raise LearningError("INVALID_MODELS_REQUEST", "models data must be empty")
                if self.registry is None:
                    raise LearningError("REGISTRY_UNAVAILABLE", "model registry is unavailable")
                result = self.registry.models()
            elif self.tag in {"learning_promote", "learning_rollback"}:
                clean = self._authorize(value)
                if set(clean) != {"modelVersion"}:
                    raise LearningError("INVALID_MANAGEMENT_REQUEST", "modelVersion is required")
                if self.registry is None:
                    raise LearningError("REGISTRY_UNAVAILABLE", "model registry is unavailable")
                result = self.registry.activate(clean["modelVersion"], rollback=self.tag == "learning_rollback")
            elif self.tag == "learning_feedback_review":
                clean = self._authorize(value)
                if not {"feedbackId", "action"} <= set(clean) or not set(clean) <= {"feedbackId", "action", "labels", "reason"}:
                    raise LearningError("INVALID_REVIEW", "feedbackId and action are required")
                result = self.learning.review_feedback(clean["feedbackId"], clean["action"], clean.get("labels"), clean.get("reason"))
            elif self.tag == "learning_events":
                if not set(value) <= {"after", "limit"}:
                    raise LearningError("INVALID_EVENTS_REQUEST", "unsupported event query fields")
                result = self.learning.events(value.get("after"), value.get("limit", 100))
            else:
                raise LearningError("UNKNOWN_LEARNING_OPERATION", "unknown learning operation")
            return {"tag": self.tag, "success": True, "data": result}
        except LearningError as error:
            raise RequestError(error.code, error.message) from None

