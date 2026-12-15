"""Single-worker snapshot orchestration for non-blocking full retraining."""

from concurrent.futures import Future, ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import uuid4

from ml.learning.registry import ModelRegistry
from ml.learning.service import LearningError, LearningService, _iso, _parse_time
from ml.learning.storage import fingerprint
from ml.learning.training import evaluate_candidate, train_candidate


class TrainingOrchestrator:
    def __init__(self, learning: LearningService, registry: ModelRegistry) -> None:
        self.learning, self.registry, self.config = learning, registry, learning.config
        self._executor = ProcessPoolExecutor(max_workers=1)
        self._future: Future | None = None
        self._lock = RLock()
        recovered = self._recover_interrupted()
        if recovered is not None:
            self._submit(*recovered)

    def _recover_interrupted(self) -> tuple[str, dict] | None:
        recovered = None
        with self.learning.store.transaction() as state:
            job_id = state["orchestration"]["currentJob"]
            if job_id and state["jobs"].get(job_id, {}).get("state") in {"queued", "training", "evaluating"}:
                job = state["jobs"][job_id]
                snapshot_entry = state["snapshots"].get(job["snapshotId"])
                if job["retryCount"] < self.config.max_worker_retries and snapshot_entry is not None:
                    try:
                        snapshot = json.loads(Path(snapshot_entry["path"]).read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        snapshot = None
                    if snapshot is not None and fingerprint({"training": snapshot["acceptedTraining"], "evaluation": snapshot["acceptedEvaluation"]}) == snapshot["datasetFingerprint"]:
                        job["retryCount"] += 1
                        job["state"] = "queued"
                        recovered = (job_id, snapshot)
                        self.learning._event(state, "training_recovered", {"jobId": job_id, "retryCount": job["retryCount"]})
                if recovered is None:
                    job["state"] = "interrupted"
                    job["finishedAt"] = _iso(datetime.now(timezone.utc))
                    state["orchestration"]["currentJob"] = None
                    state["lastTrainingResult"] = {"jobId": job_id, "state": "interrupted"}
                    self.learning._event(state, "training_failed", {"jobId": job_id, "reason": "service_restart"})
        return recovered

    def _cooldown_ready(self, state: dict) -> bool:
        last = state["orchestration"]["lastAttemptAt"]
        return last is None or _parse_time(last, "lastAttemptAt") + timedelta(hours=self.config.minimum_training_interval_hours) <= datetime.now(timezone.utc)

    def request(self, *, manual: bool = False) -> dict:
        with self._lock:
            now = datetime.now(timezone.utc)
            with self.learning.store.transaction() as state:
                orchestration = state["orchestration"]
                if orchestration["currentJob"] is not None:
                    raise LearningError("TRAINING_ALREADY_ACTIVE", "a training job is already active")
                count = self.learning._new_training_count(state)
                if not manual:
                    if not state["enabled"]:
                        raise LearningError("LEARNING_DISABLED", "continuous learning is disabled")
                    if count < self.config.retraining_examples:
                        raise LearningError("RETRAINING_THRESHOLD_NOT_MET", "not enough new training examples")
                    if not self._cooldown_ready(state):
                        orchestration["pendingTrigger"] = True
                        raise LearningError("TRAINING_COOLDOWN", "automatic training cooldown is active")
                snapshot_id, job_id = str(uuid4()), str(uuid4())
                snapshot = {
                    "schemaVersion": 1, "snapshotId": snapshot_id, "createdAt": _iso(now),
                    "activeModelVersion": state["registry"]["activeModel"],
                    "acceptedTraining": state["acceptedTraining"],
                    "acceptedEvaluation": state["acceptedEvaluation"],
                    "newTrainingExamples": count, "configuration": {
                        "maxFeatures": self.config.max_tfidf_features,
                        "calibrationFolds": self.config.calibration_folds,
                        "minimumPrecision": self.config.minimum_precision,
                    },
                }
                snapshot["datasetFingerprint"] = fingerprint({"training": snapshot["acceptedTraining"], "evaluation": snapshot["acceptedEvaluation"]})
                snapshot_path = self.config.state_directory / "snapshots" / f"{snapshot_id}.json"
                snapshot_path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile("w", dir=snapshot_path.parent, prefix=".snapshot.", encoding="utf-8", delete=False) as stream:
                    json.dump(snapshot, stream, indent=2, sort_keys=True, allow_nan=False)
                    stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
                    temporary = Path(stream.name)
                temporary.replace(snapshot_path)
                state["snapshots"][snapshot_id] = {"snapshotId": snapshot_id, "path": str(snapshot_path), "fingerprint": snapshot["datasetFingerprint"], "createdAt": snapshot["createdAt"], "jobId": job_id}
                state["jobs"][job_id] = {"jobId": job_id, "snapshotId": snapshot_id, "state": "queued", "manual": manual, "retryCount": 0, "createdAt": _iso(now), "startedAt": None, "finishedAt": None, "candidateModel": None, "error": None}
                orchestration.update(currentJob=job_id, lastAttemptAt=_iso(now), lastAttemptSequence=len(state["acceptedTraining"]), pendingTrigger=False)
                self.learning._event(state, "training_started", {"jobId": job_id, "snapshotId": snapshot_id, "manual": manual})
            self._submit(job_id, snapshot)
            return {"jobId": job_id, "snapshotId": snapshot_id, "state": "queued"}

    def maybe_start(self) -> dict | None:
        state = self.learning.store.snapshot()
        if not state["enabled"] or state["orchestration"]["currentJob"] is not None:
            return None
        if self.learning._new_training_count(state) < self.config.retraining_examples or not self._cooldown_ready(state):
            return None
        return self.request(manual=False)

    def _submit(self, job_id: str, snapshot: dict) -> None:
        with self.learning.store.transaction() as state:
            state["jobs"][job_id]["state"] = "training"
            state["jobs"][job_id]["startedAt"] = _iso(datetime.now(timezone.utc))
        model_root = self.config.state_directory / "models"
        self._future = self._executor.submit(train_candidate, snapshot, self.config, model_root)
        self._future.add_done_callback(lambda future: self._completed(job_id, snapshot, future))

    def _completed(self, job_id: str, snapshot: dict, future: Future) -> None:
        try:
            candidate = future.result()
            with self.learning.store.transaction() as state:
                state["jobs"][job_id]["state"] = "evaluating"
                state["jobs"][job_id]["candidateModel"] = candidate["modelVersion"]
            registry_state = self.learning.store.snapshot()["registry"]
            active_entry = registry_state["models"].get(registry_state["activeModel"])
            report = evaluate_candidate(
                candidate, snapshot, self.config,
                self.registry.production_bundle, self.registry.production_vectorizer,
                current_entry=active_entry,
            )
            self.registry.register_candidate(candidate, report)
            with self.learning.store.transaction() as state:
                job = state["jobs"][job_id]
                job["state"] = report["outcome"]
                job["finishedAt"] = _iso(datetime.now(timezone.utc))
                state["orchestration"]["currentJob"] = None
                state["lastTrainingResult"] = {"jobId": job_id, "state": job["state"], "candidateModelVersion": candidate["modelVersion"]}
                self.learning._event(state, "training_completed", state["lastTrainingResult"])
            if report["promotionEligible"] and self.config.automatic_model_promotion and self.learning.store.snapshot()["enabled"]:
                self.registry.activate(candidate["modelVersion"])
        except Exception as error:
            retry = False
            with self.learning.store.transaction() as state:
                job = state["jobs"][job_id]
                if job["retryCount"] < self.config.max_worker_retries and job["state"] == "training":
                    job["retryCount"] += 1
                    retry = True
                else:
                    job["state"] = "failed"
                    job["finishedAt"] = _iso(datetime.now(timezone.utc))
                    job["error"] = {"type": type(error).__name__, "message": str(error)[:500]}
                    state["orchestration"]["currentJob"] = None
                    state["lastTrainingResult"] = {"jobId": job_id, "state": "failed", "errorType": type(error).__name__}
                    self.learning._event(state, "training_failed", state["lastTrainingResult"])
            if retry:
                self._submit(job_id, snapshot)

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=False)

