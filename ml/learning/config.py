"""Validated continuous-learning configuration and environment mapping."""

from dataclasses import dataclass, field
from math import isfinite
import os
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1]


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    if raw.lower() in {"1", "true", "yes", "on"}:
        return True
    if raw.lower() in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean")


@dataclass(frozen=True, slots=True)
class LearningConfig:
    enabled_default: bool = False
    retraining_examples: int = 15
    minimum_training_interval_hours: float = 24.0
    minimum_valid_voters: int = 3
    positive_consensus: float = 0.70
    negative_consensus: float = 0.30
    minimum_resolved_labels: int = 5
    minimum_candidate_uncertainty: float = 0.75
    random_exploration_probability: float = 0.10
    rejected_poll_cooldown_days: int = 30
    feedback_training_allocation: float = 0.80
    feedback_evaluation_allocation: float = 0.20
    max_tfidf_features: int = 850
    max_concurrent_training_jobs: int = 1
    automatic_model_promotion: bool = True
    previous_models_retained: int = 2
    reservation_ttl_minutes: int = 30
    confirmed_reservation_ttl_days: int = 7
    max_feedback_payload_bytes: int = 256 * 1024
    max_worker_retries: int = 1
    failed_candidates_retained: int = 3
    calibration_folds: int = 5
    minimum_precision: float = 0.05
    promotion_macro_f2_improvement: float = 0.01
    promotion_max_precision_regression: float = 0.01
    promotion_max_category_f2_regression: float = 0.05
    historical_max_macro_f2_regression: float = 0.03
    minimum_promotion_examples: int = 20
    minimum_promotion_resolved_labels: int = 100
    state_directory: Path = _ROOT / "runtime" / "learning"
    source_data_directory: Path = _ROOT / "learning" / "data"
    management_token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        for name in ("state_directory", "source_data_directory"):
            object.__setattr__(self, name, Path(getattr(self, name)))
        positive_integers = (
            "retraining_examples", "minimum_valid_voters", "minimum_resolved_labels",
            "rejected_poll_cooldown_days", "max_tfidf_features",
            "max_concurrent_training_jobs", "previous_models_retained",
            "reservation_ttl_minutes", "confirmed_reservation_ttl_days",
            "max_feedback_payload_bytes", "failed_candidates_retained",
            "calibration_folds", "minimum_promotion_examples",
            "minimum_promotion_resolved_labels",
        )
        for name in positive_integers:
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.max_worker_retries) is not int or self.max_worker_retries < 0:
            raise ValueError("max_worker_retries must be a nonnegative integer")
        if self.max_concurrent_training_jobs != 1:
            raise ValueError("only one concurrent training job is supported")
        probabilities = (
            "positive_consensus", "negative_consensus",
            "minimum_candidate_uncertainty", "random_exploration_probability",
            "feedback_training_allocation", "feedback_evaluation_allocation",
            "minimum_precision", "promotion_macro_f2_improvement",
            "promotion_max_precision_regression",
            "promotion_max_category_f2_regression",
            "historical_max_macro_f2_regression",
        )
        for name in probabilities:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a finite value in [0, 1]")
            value = float(value)
            if not isfinite(value) or not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be a finite value in [0, 1]")
            object.__setattr__(self, name, value)
        if self.negative_consensus >= self.positive_consensus:
            raise ValueError("negative_consensus must be less than positive_consensus")
        if abs(self.feedback_training_allocation + self.feedback_evaluation_allocation - 1.0) > 1e-12:
            raise ValueError("feedback allocations must sum to 1")
        interval = self.minimum_training_interval_hours
        if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not isfinite(interval) or interval < 0:
            raise ValueError("minimum_training_interval_hours must be finite and nonnegative")
        object.__setattr__(self, "minimum_training_interval_hours", float(interval))
        if not isinstance(self.management_token, str):
            raise ValueError("management_token must be a string")

    @classmethod
    def from_environment(cls) -> "LearningConfig":
        get = os.environ.get
        return cls(
            enabled_default=_bool("ML_LEARNING_ENABLED", False),
            retraining_examples=int(get("ML_LEARNING_RETRAINING_EXAMPLES", "15")),
            minimum_training_interval_hours=float(get("ML_LEARNING_INTERVAL_HOURS", "24")),
            minimum_valid_voters=int(get("ML_LEARNING_MIN_VOTERS", "3")),
            positive_consensus=float(get("ML_LEARNING_POSITIVE_CONSENSUS", "0.70")),
            negative_consensus=float(get("ML_LEARNING_NEGATIVE_CONSENSUS", "0.30")),
            minimum_resolved_labels=int(get("ML_LEARNING_MIN_RESOLVED_LABELS", "5")),
            minimum_candidate_uncertainty=float(get("ML_LEARNING_MIN_UNCERTAINTY", "0.75")),
            random_exploration_probability=float(get("ML_LEARNING_EXPLORATION", "0.10")),
            rejected_poll_cooldown_days=int(get("ML_LEARNING_REJECTED_COOLDOWN_DAYS", "30")),
            feedback_training_allocation=float(get("ML_LEARNING_TRAIN_ALLOCATION", "0.80")),
            feedback_evaluation_allocation=float(get("ML_LEARNING_EVAL_ALLOCATION", "0.20")),
            max_tfidf_features=int(get("ML_LEARNING_MAX_FEATURES", "850")),
            max_concurrent_training_jobs=int(get("ML_LEARNING_MAX_TRAINING_JOBS", "1")),
            automatic_model_promotion=_bool("ML_LEARNING_AUTO_PROMOTION", True),
            previous_models_retained=int(get("ML_LEARNING_PREVIOUS_MODELS", "2")),
            reservation_ttl_minutes=int(get("ML_LEARNING_RESERVATION_TTL_MINUTES", "30")),
            confirmed_reservation_ttl_days=int(get("ML_LEARNING_CONFIRMED_TTL_DAYS", "7")),
            max_feedback_payload_bytes=int(get("ML_LEARNING_MAX_FEEDBACK_BYTES", str(256 * 1024))),
            max_worker_retries=int(get("ML_LEARNING_WORKER_RETRIES", "1")),
            failed_candidates_retained=int(get("ML_LEARNING_FAILED_CANDIDATES", "3")),
            calibration_folds=int(get("ML_LEARNING_CALIBRATION_FOLDS", "5")),
            minimum_precision=float(get("ML_LEARNING_MINIMUM_PRECISION", "0.05")),
            promotion_macro_f2_improvement=float(get("ML_LEARNING_PROMOTION_F2_GAIN", "0.01")),
            promotion_max_precision_regression=float(get("ML_LEARNING_MAX_PRECISION_REGRESSION", "0.01")),
            promotion_max_category_f2_regression=float(get("ML_LEARNING_MAX_CATEGORY_F2_REGRESSION", "0.05")),
            historical_max_macro_f2_regression=float(get("ML_LEARNING_HISTORICAL_F2_REGRESSION", "0.03")),
            minimum_promotion_examples=int(get("ML_LEARNING_MIN_PROMOTION_EXAMPLES", "20")),
            minimum_promotion_resolved_labels=int(get("ML_LEARNING_MIN_PROMOTION_LABELS", "100")),
            state_directory=Path(get("ML_LEARNING_STATE_DIR", _ROOT / "runtime" / "learning")),
            source_data_directory=Path(get("ML_LEARNING_SOURCE_DATA", _ROOT / "learning" / "data")),
            management_token=get("ML_LEARNING_MANAGEMENT_TOKEN", ""),
        )

