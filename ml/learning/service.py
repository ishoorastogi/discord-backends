"""Transport-independent learning workflow facade."""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hmac
import json
from math import isfinite
import random
from uuid import uuid4

from ml.classification.models.categories import CATEGORIES
from ml.learning.config import LearningConfig
from ml.learning.consensus import resolve_consensus
from ml.learning.identity import candidate_identity, normalized_title, title_group
from ml.learning.source_data import load_partition
from ml.learning.storage import AtomicJSONStore, fingerprint


class LearningError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_time(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise LearningError("INVALID_TIMESTAMP", f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise LearningError("INVALID_TIMESTAMP", f"{field} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None:
        raise LearningError("INVALID_TIMESTAMP", f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _nonempty(value: object, field: str, maximum: int = 2048) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise LearningError("INVALID_FIELD", f"{field} must be a nonempty string")
    return value


class LearningService:
    def __init__(
        self, config: LearningConfig, *, store: AtomicJSONStore | None = None,
        rng: random.Random | None = None, clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.config = config
        self.store = store or AtomicJSONStore(config.state_directory, enabled_default=config.enabled_default)
        self._rng = rng or random.SystemRandom()
        self._clock = clock
        training = load_partition(config.source_data_directory, "train")
        heldout = load_partition(config.source_data_directory, "heldout")
        self._source_training_groups = {title_group(item.text) for item in training}
        self._source_heldout_groups = {title_group(item.text) for item in heldout}
        # The frozen academic split is immutable even where normalized titles
        # collide. New feedback excludes the union and never crosses its own
        # deterministic title-group partition.

    def authorized(self, token: object) -> bool:
        configured = self.config.management_token
        return bool(configured) and isinstance(token, str) and hmac.compare_digest(configured, token)

    def _event(self, state: dict, event_type: str, data: dict | None = None) -> dict:
        state["eventSequence"] += 1
        event = {"id": str(state["eventSequence"]), "type": event_type, "createdAt": _iso(self._clock()), "data": data or {}}
        state["events"].append(event)
        if len(state["events"]) > 2000:
            del state["events"][:-2000]
        return event

    def set_enabled(self, enabled: bool) -> dict:
        if type(enabled) is not bool:
            raise LearningError("INVALID_ENABLED_STATE", "enabled must be a boolean")
        with self.store.transaction() as state:
            changed = state["enabled"] != enabled
            state["enabled"] = enabled
            if changed:
                self._event(state, "learning_enabled" if enabled else "learning_disabled")
        return {"enabled": enabled, "changed": changed}

    def _expire(self, state: dict) -> None:
        now = self._clock()
        for reservation in state["reservations"].values():
            if reservation["status"] in {"pending", "confirmed"} and _parse_time(reservation["expiresAt"], "expiresAt") <= now:
                reservation["status"] = "expired"
                reservation["updatedAt"] = _iso(now)

    @staticmethod
    def _candidate(value: object, index: int) -> dict:
        if type(value) is not dict:
            raise LearningError("INVALID_CANDIDATE", f"candidate {index} must be an object")
        allowed = {
            "id", "company", "role", "location", "locations", "applicationUrl", "datePosted",
            "status", "categories", "probabilities", "uncertainty", "overallUncertainty", "modelVersion",
            "learningMetadata",
        }
        if not set(value) <= allowed:
            raise LearningError("INVALID_CANDIDATE", f"candidate {index} contains unsupported fields")
        required = {"id", "company", "role", "applicationUrl", "status", "categories", "modelVersion"}
        if not required <= set(value):
            raise LearningError("INVALID_CANDIDATE", f"candidate {index} is missing required fields")
        result = dict(value)
        for field in ("id", "company", "role", "applicationUrl", "modelVersion", "status"):
            _nonempty(result[field], field)
        categories = result["categories"]
        if type(categories) is not list or any(category not in CATEGORIES for category in categories) or len(set(categories)) != len(categories):
            raise LearningError("INVALID_CANDIDATE", f"candidate {index} has invalid categories")
        zero = result["status"] == "zero_feature_abstention"
        if not zero:
            if result["status"] not in {"classified", "no_categories"}:
                raise LearningError("INVALID_CANDIDATE", f"candidate {index} has invalid status")
            for field in ("probabilities", "uncertainty"):
                mapping = result.get(field)
                if type(mapping) is not dict or set(mapping) != set(CATEGORIES):
                    raise LearningError("INVALID_CANDIDATE", f"candidate {index} has invalid {field}")
                if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) or not 0 <= v <= 1 for v in mapping.values()):
                    raise LearningError("INVALID_CANDIDATE", f"candidate {index} has invalid {field}")
            overall = result.get("overallUncertainty")
            if isinstance(overall, bool) or not isinstance(overall, (int, float)) or not isfinite(overall) or not 0 <= overall <= 1:
                raise LearningError("INVALID_CANDIDATE", f"candidate {index} has invalid overallUncertainty")
        result["normalizedTitle"] = normalized_title(result["role"])
        result["titleGroup"] = title_group(result["role"])
        result["candidateId"] = candidate_identity(result["id"], result["role"])
        result["zeroFeatureAbstention"] = zero
        return result

    def select_candidate(self, candidates: object) -> dict:
        if type(candidates) is not list or len(candidates) > 10_000:
            raise LearningError("INVALID_CANDIDATES", "candidates must be an array of at most 10000 records")
        validated = [self._candidate(value, index) for index, value in enumerate(candidates)]
        now = self._clock()
        with self.store.transaction() as state:
            if not state["enabled"]:
                raise LearningError("LEARNING_DISABLED", "continuous learning is disabled")
            self._expire(state)
            represented = set(self._source_training_groups) | set(self._source_heldout_groups)
            represented |= {item["titleGroup"] for name in ("acceptedTraining", "acceptedEvaluation") for item in state[name].values()}
            active = {item["titleGroup"] for item in state["reservations"].values() if item["status"] in {"pending", "confirmed"}}
            cooldown = {
                item["titleGroup"] for item in state["rejectedFeedback"].values()
                if _parse_time(item["updatedAt"], "updatedAt") + timedelta(days=self.config.rejected_poll_cooldown_days) > now
            }
            unique: dict[str, dict] = {}
            for item in validated:
                group = item["titleGroup"]
                if group in represented or group in active or group in cooldown:
                    continue
                prior = unique.get(group)
                if prior is None or (item["candidateId"], item["id"]) < (prior["candidateId"], prior["id"]):
                    unique[group] = item
            eligible = list(unique.values())
            if not eligible:
                raise LearningError("NO_ELIGIBLE_CANDIDATE", "no supplied candidate is eligible")
            explore = self._rng.random() < self.config.random_exploration_probability
            if explore:
                selected = self._rng.choice(sorted(eligible, key=lambda item: (item["candidateId"], item["id"])))
                method = "random_exploration"
            else:
                uncertain = [item for item in eligible if item["zeroFeatureAbstention"] or item.get("overallUncertainty", -1) >= self.config.minimum_candidate_uncertainty]
                if not uncertain:
                    raise LearningError("NO_ELIGIBLE_CANDIDATE", "no candidate meets the uncertainty policy")
                selected = min(
                    uncertain,
                    key=lambda item: (
                        0 if item["zeroFeatureAbstention"] else 1,
                        -float(item.get("overallUncertainty", -1)), item["candidateId"], item["id"],
                    ),
                )
                method = "zero_feature" if selected["zeroFeatureAbstention"] else "uncertainty"
            reservation_id = str(uuid4())
            reservation = {
                "reservationId": reservation_id, "status": "pending", "pollId": None,
                "candidateId": selected["candidateId"], "internshipId": selected["id"],
                "title": selected["role"], "normalizedTitle": selected["normalizedTitle"],
                "titleGroup": selected["titleGroup"], "modelVersion": selected["modelVersion"],
                "selectionMethod": method, "candidate": selected,
                "createdAt": _iso(now), "updatedAt": _iso(now),
                "expiresAt": _iso(now + timedelta(minutes=self.config.reservation_ttl_minutes)),
            }
            state["reservations"][reservation_id] = reservation
            self._event(state, "candidate_reserved", {"reservationId": reservation_id})
        return reservation

    def confirm_candidate(self, reservation_id: object, poll_id: object) -> dict:
        reservation_id = _nonempty(reservation_id, "reservationId")
        poll_id = _nonempty(poll_id, "pollId")
        now = self._clock()
        with self.store.transaction() as state:
            self._expire(state)
            reservation = state["reservations"].get(reservation_id)
            if reservation is None:
                raise LearningError("RESERVATION_NOT_FOUND", "candidate reservation was not found")
            if reservation["status"] == "confirmed" and reservation["pollId"] == poll_id:
                return dict(reservation)
            if reservation["status"] != "pending":
                raise LearningError("RESERVATION_NOT_ACTIVE", "candidate reservation is not pending")
            if any(item["pollId"] == poll_id and key != reservation_id for key, item in state["reservations"].items()):
                raise LearningError("POLL_ALREADY_RESERVED", "poll identifier is already in use")
            reservation.update(status="confirmed", pollId=poll_id, updatedAt=_iso(now), expiresAt=_iso(now + timedelta(days=self.config.confirmed_reservation_ttl_days)))
            self._event(state, "candidate_confirmed", {"reservationId": reservation_id, "pollId": poll_id})
            return dict(reservation)

    def cancel_candidate(self, reservation_id: object) -> dict:
        reservation_id = _nonempty(reservation_id, "reservationId")
        with self.store.transaction() as state:
            reservation = state["reservations"].get(reservation_id)
            if reservation is None:
                raise LearningError("RESERVATION_NOT_FOUND", "candidate reservation was not found")
            if reservation["status"] in {"completed", "cancelled"}:
                return dict(reservation)
            if reservation["status"] not in {"pending", "confirmed", "expired"}:
                raise LearningError("RESERVATION_NOT_ACTIVE", "candidate reservation cannot be cancelled")
            reservation["status"] = "cancelled"
            reservation["updatedAt"] = _iso(self._clock())
            self._event(state, "candidate_cancelled", {"reservationId": reservation_id})
            return dict(reservation)

    def _validate_feedback(self, payload: object) -> tuple[dict, str]:
        try:
            size = len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode())
        except (TypeError, ValueError) as error:
            raise LearningError("INVALID_FEEDBACK", "feedback must be JSON-compatible") from error
        if type(payload) is not dict or size > self.config.max_feedback_payload_bytes:
            raise LearningError("INVALID_FEEDBACK", "feedback must be an object within the payload limit")
        required = {
            "submissionId", "pollId", "reservationId", "internshipId", "company", "title",
            "applicationUrl", "modelVersion", "originalClassifications", "selectionMethod",
            "pollOpenedAt", "pollClosedAt", "validVoters", "categoryVotes",
            "noneOfAboveVotes", "invalidBallots",
        }
        optional = {"location", "originalProbabilities", "originalUncertainty"}
        if not required <= set(payload) or not set(payload) <= required | optional:
            raise LearningError("INVALID_FEEDBACK", "feedback fields are missing or unsupported")
        result = dict(payload)
        for field in required - {"originalClassifications", "validVoters", "categoryVotes", "noneOfAboveVotes", "invalidBallots"}:
            _nonempty(result[field], field)
        opened, closed = _parse_time(result["pollOpenedAt"], "pollOpenedAt"), _parse_time(result["pollClosedAt"], "pollClosedAt")
        if closed <= opened:
            raise LearningError("INVALID_TIMESTAMP", "pollClosedAt must be after pollOpenedAt")
        for field in ("validVoters", "noneOfAboveVotes", "invalidBallots"):
            if type(result[field]) is not int or result[field] < 0:
                raise LearningError("INVALID_VOTE_COUNT", f"{field} must be a nonnegative integer")
        if result["noneOfAboveVotes"] > result["validVoters"]:
            raise LearningError("INVALID_VOTE_COUNT", "None of the Above votes exceed valid voters")
        votes = result["categoryVotes"]
        if type(votes) is not dict or set(votes) != set(CATEGORIES):
            raise LearningError("INVALID_VOTE_COUNT", "categoryVotes must contain every supported category")
        if any(type(value) is not int or not 0 <= value <= result["validVoters"] for value in votes.values()):
            raise LearningError("INVALID_VOTE_COUNT", "category vote counts must be bounded by valid voters")
        categories = result["originalClassifications"]
        if type(categories) is not list or any(value not in CATEGORIES for value in categories) or len(set(categories)) != len(categories):
            raise LearningError("INVALID_FEEDBACK", "originalClassifications contains unsupported categories")
        for field in ("originalProbabilities", "originalUncertainty"):
            if field in result:
                mapping = result[field]
                if type(mapping) is not dict or set(mapping) != set(CATEGORIES) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) or not 0 <= v <= 1 for v in mapping.values()):
                    raise LearningError("INVALID_FEEDBACK", f"{field} is invalid")
        return result, fingerprint(result)

    def submit_feedback(self, payload: object) -> dict:
        feedback, digest = self._validate_feedback(payload)
        now = self._clock()
        with self.store.transaction() as state:
            submission_id, poll_id = feedback["submissionId"], feedback["pollId"]
            existing = state["rawFeedback"].get(submission_id)
            if existing is not None:
                if existing["payloadFingerprint"] == digest:
                    return dict(existing["ingestionResult"])
                raise LearningError("CONFLICTING_SUBMISSION", "submission identifier was reused with different feedback")
            if any(item["payload"]["pollId"] == poll_id for item in state["rawFeedback"].values()):
                raise LearningError("DUPLICATE_POLL", "poll identifier has already been ingested")
            reservation = state["reservations"].get(feedback["reservationId"])
            if reservation is None or reservation["status"] not in {"confirmed", "expired"}:
                raise LearningError("INVALID_RESERVATION", "feedback does not reference a confirmed reservation")
            expected = (reservation["pollId"], reservation["internshipId"], reservation["modelVersion"], reservation["selectionMethod"])
            actual = (feedback["pollId"], feedback["internshipId"], feedback["modelVersion"], feedback["selectionMethod"])
            if expected != actual or normalized_title(feedback["title"]) != reservation["normalizedTitle"]:
                raise LearningError("RESERVATION_MISMATCH", "feedback conflicts with its candidate reservation")
            consensus = resolve_consensus(
                valid_voters=feedback["validVoters"], category_votes=feedback["categoryVotes"],
                none_votes=feedback["noneOfAboveVotes"], config=self.config,
            )
            consensus_state = consensus.state
            consensus_reasons = list(consensus.reasons)
            if consensus_state == "accepted":
                related = [
                    item for name in ("acceptedTraining", "acceptedEvaluation")
                    for item in state[name].values() if item["titleGroup"] == reservation["titleGroup"]
                ]
                if any(
                    old_value is not None and consensus.labels[category] is not None
                    and old_value != consensus.labels[category]
                    for item in related for category, old_value in item["labels"].items()
                ):
                    consensus_state = "pending_review"
                    consensus_reasons.append("conflicting_title_group_evidence")
            record = {
                "feedbackId": submission_id, "payload": feedback, "payloadFingerprint": digest,
                "candidateId": reservation["candidateId"], "titleGroup": reservation["titleGroup"],
                "normalizedTitle": reservation["normalizedTitle"], "labels": consensus.labels,
                "agreement": consensus.agreement, "noneAgreement": consensus.none_agreement,
                "resolvedLabels": consensus.resolved_count, "state": consensus_state,
                "reasons": consensus_reasons, "createdAt": _iso(now), "updatedAt": _iso(now),
            }
            if consensus_state == "accepted":
                assignment = state["partitionAssignments"].get(reservation["titleGroup"])
                if assignment is None:
                    bucket = int(reservation["titleGroup"][:16], 16) / float(16**16)
                    assignment = "training" if bucket < self.config.feedback_training_allocation else "evaluation"
                    state["partitionAssignments"][reservation["titleGroup"]] = assignment
                record["partition"] = assignment
                collection = "acceptedTraining" if assignment == "training" else "acceptedEvaluation"
                state[collection][submission_id] = record
                result_state = f"accepted_{assignment}"
            elif consensus_state == "rejected":
                state["rejectedFeedback"][submission_id] = record
                result_state = "rejected"
            else:
                state["pendingReview"][submission_id] = record
                result_state = "pending_review"
            result = {
                "feedbackId": submission_id, "state": result_state,
                "partition": record.get("partition"), "resolvedLabels": consensus.resolved_count,
                "labels": consensus.labels, "reasons": consensus_reasons, "idempotent": False,
            }
            record["ingestionResult"] = result
            state["rawFeedback"][submission_id] = record
            reservation["status"] = "completed"
            reservation["updatedAt"] = _iso(now)
            self._event(state, "feedback_ingested", {"feedbackId": submission_id, "state": result_state})
            if self._new_training_count(state) >= self.config.retraining_examples:
                state["orchestration"]["pendingTrigger"] = True
        return result

    @staticmethod
    def _new_training_count(state: dict) -> int:
        sequence = state["orchestration"]["lastAttemptSequence"]
        return max(0, len(state["acceptedTraining"]) - sequence)

    def status(self) -> dict:
        with self.store.transaction() as state:
            self._expire(state)
            count = self._new_training_count(state)
            active_reservations = sum(item["status"] in {"pending", "confirmed"} for item in state["reservations"].values())
            registry = state["registry"]
            current_job = state["orchestration"]["currentJob"]
            latest_version = next(reversed(registry["models"]), None)
            latest_report = state["evaluationReports"].get(latest_version) if latest_version else None
            last_attempt = state["orchestration"]["lastAttemptAt"]
            cooldown_until = None
            cooldown_active = False
            if last_attempt is not None:
                until = _parse_time(last_attempt, "lastAttemptAt") + timedelta(hours=self.config.minimum_training_interval_hours)
                cooldown_until, cooldown_active = _iso(until), until > self._clock()
            return {
                "enabled": state["enabled"], "activeModelVersion": registry["activeModel"],
                "previousModelVersions": list(registry["previousModels"]),
                "acceptedFeedbackCount": len(state["acceptedTraining"]) + len(state["acceptedEvaluation"]),
                "acceptedTrainingFeedbackCount": len(state["acceptedTraining"]),
                "acceptedEvaluationFeedbackCount": len(state["acceptedEvaluation"]),
                "rejectedFeedbackCount": len(state["rejectedFeedback"]),
                "pendingReviewFeedbackCount": len(state["pendingReview"]),
                "activeCandidateReservationCount": active_reservations,
                "newTrainingEligibleExamples": count, "retrainingThreshold": self.config.retraining_examples,
                "remainingBeforeRetraining": max(0, self.config.retraining_examples - count),
                "automaticTrainingCooldown": {"active": cooldown_active, "eligibleAt": cooldown_until},
                "pendingAutomaticTraining": state["orchestration"]["pendingTrigger"],
                "currentTrainingJob": current_job,
                "currentTrainingState": state["jobs"].get(current_job, {}).get("state") if current_job else None,
                "lastTrainingResult": state["lastTrainingResult"],
                "latestCandidateModel": latest_version,
                "latestEvaluationResult": latest_report,
                "promotionEligibility": latest_report.get("promotionEligible") if latest_report else None,
                "lastPromotionResult": state["lastPromotionResult"], "lastRollbackResult": state["lastRollbackResult"],
            }

    def events(self, after: object = None, limit: object = 100) -> dict:
        if after is not None and (not isinstance(after, str) or not after.isdigit()):
            raise LearningError("INVALID_CURSOR", "after must be a numeric event identifier")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise LearningError("INVALID_LIMIT", "limit must be from 1 through 500")
        cursor = int(after or 0)
        events = [event for event in self.store.snapshot()["events"] if int(event["id"]) > cursor][:limit]
        return {"events": events, "nextCursor": events[-1]["id"] if events else str(cursor)}

    def review_feedback(self, feedback_id: object, action: object, labels: object = None, reason: object = None) -> dict:
        feedback_id, action = _nonempty(feedback_id, "feedbackId"), _nonempty(action, "action")
        if action not in {"approve", "reject", "correct", "invalidate"}:
            raise LearningError("INVALID_REVIEW_ACTION", "unsupported review action")
        if reason is not None:
            _nonempty(reason, "reason")
        with self.store.transaction() as state:
            record = None
            source = None
            for name in ("pendingReview", "acceptedTraining", "acceptedEvaluation", "rejectedFeedback"):
                if feedback_id in state[name]:
                    record, source = state[name][feedback_id], name
                    break
            if record is None:
                raise LearningError("FEEDBACK_NOT_FOUND", "feedback record was not found")
            original = dict(record)
            if action in {"correct", "approve"} and labels is not None:
                if type(labels) is not dict or set(labels) != set(CATEGORIES) or any(value not in (0, 1, None) for value in labels.values()):
                    raise LearningError("INVALID_LABEL_OVERRIDE", "labels must contain all categories with 0, 1, or null")
                record["labels"] = dict(labels)
                record["resolvedLabels"] = sum(value is not None for value in labels.values())
            if action in {"approve", "correct"}:
                if record["resolvedLabels"] < self.config.minimum_resolved_labels:
                    raise LearningError("INSUFFICIENT_RESOLVED_LABELS", "reviewed feedback has too few resolved labels")
                assignment = state["partitionAssignments"].get(record["titleGroup"])
                if assignment is None:
                    assignment = "training" if int(record["titleGroup"][:16], 16) / float(16**16) < self.config.feedback_training_allocation else "evaluation"
                    state["partitionAssignments"][record["titleGroup"]] = assignment
                target = "acceptedTraining" if assignment == "training" else "acceptedEvaluation"
                record.update(state="accepted", partition=assignment)
            else:
                target = "rejectedFeedback"
                record.update(state="rejected", partition=None)
            for name in ("pendingReview", "acceptedTraining", "acceptedEvaluation", "rejectedFeedback"):
                state[name].pop(feedback_id, None)
            record["override"] = {"action": action, "labels": labels, "reason": reason, "reviewedAt": _iso(self._clock()), "original": {"state": original["state"], "labels": original["labels"]}}
            record["updatedAt"] = _iso(self._clock())
            state[target][feedback_id] = record
            state["rawFeedback"][feedback_id] = record
            self._event(state, "feedback_reviewed", {"feedbackId": feedback_id, "action": action})
            return {"feedbackId": feedback_id, "state": record["state"], "partition": record.get("partition")}

