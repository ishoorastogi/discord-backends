"""Persistent candidate registry, atomic activation, retention, and rollback."""

from datetime import datetime, timezone
from pathlib import Path
import shutil

import numpy as np

from ml.artifact.loader import load_artifacts
from ml.classification.contracts import InternshipRecord
from ml.classification.models.log_reg.classifier import LogisticRegressionClassifier
from ml.classification.tf_idf.transformer import FrozenTfidfTransformer
from ml.classification.txt_processor.processor import TextProcessor
from ml.learning.config import LearningConfig
from ml.learning.service import LearningError, LearningService
from ml.learning.training import load_candidate_bundle


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ModelRegistry:
    def __init__(self, learning: LearningService, inference_service, *, production_bundle: Path, production_vectorizer: Path) -> None:
        self.learning = learning
        self.inference = inference_service
        self.config: LearningConfig = learning.config
        self.production_bundle = Path(production_bundle)
        self.production_vectorizer = Path(production_vectorizer)
        with self.learning.store.transaction() as state:
            registry = state["registry"]
            if registry["activeModel"] is None:
                version = inference_service.model_version
                registry["activeModel"] = version
                registry["models"][version] = {
                    "modelVersion": version, "state": "active", "kind": "production",
                    "artifactPath": str(self.production_bundle), "vectorizerPath": str(self.production_vectorizer),
                    "createdAt": _now(), "evaluation": None,
                }
        persisted = self.learning.store.snapshot()["registry"]
        active = persisted["activeModel"]
        if active != inference_service.model_version:
            entry = persisted["models"].get(active)
            if entry is None:
                raise RuntimeError("persisted active model is missing from the registry")
            pipeline = self._pipeline(entry)
            inference_service.replace_pipeline(*pipeline, active)
            health = inference_service.classify_one(InternshipRecord("startup-health", "", "software engineer intern", "", [], "", 0))
            if health.model_version != active or len(health.prediction.scores) != 9:
                raise RuntimeError("persisted active model failed startup recovery")

    def register_candidate(self, candidate: dict, report: dict) -> dict:
        version = candidate["modelVersion"]
        with self.learning.store.transaction() as state:
            registry = state["registry"]
            model_state = report["outcome"]
            entry = {
                "modelVersion": version, "state": model_state, "kind": "managed",
                "artifactPath": candidate["artifactPath"], "vectorizerPath": str(Path(candidate["artifactPath"]) / "vectorizer.joblib"),
                "createdAt": candidate["metadata"]["createdAt"], "evaluation": report,
                "activationFailures": 0,
            }
            registry["models"][version] = entry
            state["evaluationReports"][version] = report
            self.learning._event(state, "candidate_evaluation_completed", {"modelVersion": version, "outcome": model_state})
            if model_state != "promotion_eligible":
                self.learning._event(state, "candidate_rejected", {"modelVersion": version, "outcome": model_state})
        return entry

    def models(self) -> dict:
        registry = self.learning.store.snapshot()["registry"]
        return {"activeModel": registry["activeModel"], "previousModels": list(registry["previousModels"]), "models": list(registry["models"].values())}

    def _pipeline(self, entry: dict):
        if entry["kind"] == "production":
            loaded = load_artifacts(Path(entry["artifactPath"]), Path(entry["vectorizerPath"]))
            state = loaded.model
            vectorizer = loaded.vectorizer
        else:
            loaded = load_candidate_bundle(Path(entry["artifactPath"]))
            document, vectorizer = loaded["model"], loaded["vectorizer"]
            state = type("State", (), {
                "categories": tuple(document["categories"]), "thresholds": np.asarray(document["thresholds"]),
                "weights": np.asarray(document["weights"]), "bias": np.asarray(document["bias"]),
                "constant_mask": np.asarray(document["constant_mask"]), "constant_values": np.asarray(document["constant_values"]),
            })
        transformer = FrozenTfidfTransformer(vectorizer, feature_count=state.weights.shape[0])
        model = LogisticRegressionClassifier(
            categories=state.categories, thresholds=state.thresholds, weights=state.weights,
            bias=state.bias, constant_mask=state.constant_mask, constant_values=state.constant_values,
        )
        return TextProcessor(), transformer, model

    def activate(self, version: str, *, rollback: bool = False) -> dict:
        snapshot = self.learning.store.snapshot()
        registry = snapshot["registry"]
        entry = registry["models"].get(version)
        if entry is None:
            raise LearningError("MODEL_NOT_FOUND", "model version is not registered")
        if not rollback and (entry["state"] != "promotion_eligible" or not entry.get("evaluation", {}).get("promotionEligible")):
            raise LearningError("MODEL_NOT_ELIGIBLE", "candidate did not pass mandatory promotion gates")
        if rollback and version not in registry["previousModels"]:
            raise LearningError("ROLLBACK_TARGET_NOT_RETAINED", "model is not a retained rollback target")
        old_pipeline = self.inference.pipeline_snapshot()
        old_version = registry["activeModel"]
        try:
            pipeline = self._pipeline(entry)
            self.inference.replace_pipeline(*pipeline, version)
            health = self.inference.classify_one(InternshipRecord("health", "", "software engineer intern", "", [], "", 0))
            if health.model_version != version or len(health.prediction.scores) != 9:
                raise RuntimeError("post-activation inference health check failed")
            with self.learning.store.transaction() as state:
                live = state["registry"]
                prior = live["activeModel"]
                if prior and prior != version:
                    live["models"][prior]["state"] = "previous"
                    live["previousModels"] = [prior] + [item for item in live["previousModels"] if item not in {prior, version}]
                live["previousModels"] = live["previousModels"][: self.config.previous_models_retained]
                live["activeModel"] = version
                live["models"][version]["state"] = "active"
                history = {"from": prior, "to": version, "at": _now(), "kind": "rollback" if rollback else "promotion"}
                live["rollbackHistory" if rollback else "activationHistory"].append(history)
                if rollback:
                    state["lastRollbackResult"] = history
                    self.learning._event(state, "rollback_completed", history)
                else:
                    state["lastPromotionResult"] = history
                    self.learning._event(state, "candidate_promoted", history)
            self._apply_retention()
            return {"activeModelVersion": version, "previousModelVersion": old_version}
        except Exception as error:
            self.inference.replace_pipeline(*old_pipeline[:3], old_pipeline[3])
            restored = self.inference.classify_one(InternshipRecord("rollback-health", "", "software engineer intern", "", [], "", 0))
            if restored.model_version != old_pipeline[3]:
                raise RuntimeError("automatic rollback health check failed") from error
            with self.learning.store.transaction() as state:
                failed = state["registry"]["models"].get(version)
                if failed is not None:
                    failed["state"] = "activation_failed"
                    failed["activationFailures"] = failed.get("activationFailures", 0) + 1
                self.learning._event(state, "activation_failed", {"modelVersion": version, "errorType": type(error).__name__})
            if isinstance(error, LearningError):
                raise
            raise LearningError("ACTIVATION_FAILED", "model activation failed and the previous model was restored") from error

    def _apply_retention(self) -> None:
        with self.learning.store.transaction() as state:
            registry = state["registry"]
            protected = {registry["activeModel"], *registry["previousModels"]}
            failed = [entry for entry in registry["models"].values() if entry["modelVersion"] not in protected and entry["kind"] == "managed"]
            failed.sort(key=lambda item: item["createdAt"], reverse=True)
            for entry in failed[self.config.failed_candidates_retained:]:
                path = Path(entry["artifactPath"])
                if entry["kind"] == "managed" and path.parent == self.config.state_directory / "models" and path.is_dir():
                    shutil.rmtree(path)
                registry["models"].pop(entry["modelVersion"], None)

