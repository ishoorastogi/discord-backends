"""Leakage-safe full retraining, masked evaluation, and candidate artifacts."""

from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import joblib
import numpy as np
from scipy.special import expit
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.model_selection import GroupKFold
from sklearn.utils.validation import check_is_fitted

from ml.artifact.loader import load_artifacts
from ml.classification.models.categories import CATEGORIES
from ml.classification.models.log_reg.learner import (
    CustomLogisticRegressionLearner,
    LogisticRegressionTrainingConfig,
)
from ml.classification.txt_processor.processor import TextProcessor
from ml.learning.config import LearningConfig
from ml.learning.identity import title_group
from ml.learning.source_data import SourceExample, load_partition
from ml.learning.storage import fingerprint


def _vectorizer(max_features: int) -> TfidfVectorizer:
    return TfidfVectorizer(
        tokenizer=str.split, token_pattern=None, lowercase=False,
        ngram_range=(1, 2), min_df=1, max_df=1.0, max_features=max_features,
    )


LEARNER_CONFIG = LogisticRegressionTrainingConfig(
    learning_rate=0.1, l2_strength=0.001, max_iter=50_000,
    tol=1e-6, consecutive_checks=2, random_state=69,
)


def _diagnostic_summary(diagnostic) -> dict:
    return {
        "initialLoss": diagnostic.initial_loss, "finalLoss": diagnostic.final_loss,
        "iterations": diagnostic.n_iter, "converged": diagnostic.converged,
        "terminationReason": diagnostic.termination_reason,
        "finalGradientNorm": diagnostic.final_gradient_norm,
        "finalUpdateNorm": diagnostic.final_update_norm,
        "resolved": diagnostic.resolved_count, "positive": diagnostic.positive_count,
    }


def _score(X, weights, bias, constants, values) -> np.ndarray:
    scores = expit(X @ weights + bias)
    scores[:, constants] = values[constants]
    return np.asarray(scores, dtype=np.float64)


def _f_beta(y: np.ndarray, predicted: np.ndarray, beta: float = 2.0) -> tuple[float, float]:
    tp = int(np.sum((y == 1) & predicted))
    fp = int(np.sum((y == 0) & predicted))
    fn = int(np.sum((y == 1) & ~predicted))
    precision = tp / (tp + fp) if tp + fp else 0.0
    denominator = (1 + beta * beta) * tp + beta * beta * fn + fp
    return ((1 + beta * beta) * tp / denominator if denominator else 0.0), precision


def calibrate_thresholds(
    texts: list[str], labels: np.ndarray, groups: list[str], config: LearningConfig,
) -> tuple[np.ndarray, dict]:
    unique_groups = len(set(groups))
    folds = min(config.calibration_folds, unique_groups)
    if folds < 2:
        raise ValueError("threshold calibration requires at least two title groups")
    oof = np.full(labels.shape, np.nan, dtype=np.float64)
    splitter = GroupKFold(n_splits=folds)
    indices = np.arange(len(texts))
    fold_reports = []
    calibration_started = perf_counter()
    for fold_index, (train_index, valid_index) in enumerate(splitter.split(indices, groups=groups)):
        vectorizer = _vectorizer(config.max_tfidf_features)
        X_train = vectorizer.fit_transform([texts[index] for index in train_index])
        X_valid = vectorizer.transform([texts[index] for index in valid_index])
        learner_started = perf_counter()
        learner = CustomLogisticRegressionLearner(config=LEARNER_CONFIG).fit(
            X_train, labels[train_index], require_two_classes=False,
        )
        fold_scores = learner.predict_probabilities(X_valid)
        fold_reports.append({
            "fold": fold_index, "trainingExamples": len(train_index),
            "validationExamples": len(valid_index),
            "trainingSeconds": perf_counter() - learner_started,
            "categories": {
                category: _diagnostic_summary(diagnostic)
                for category, diagnostic in zip(CATEGORIES, learner.state.diagnostics, strict=True)
            },
        })
        for category in range(len(CATEGORIES)):
            valid_mask = np.isfinite(labels[valid_index, category])
            if not valid_mask.any():
                continue
            oof[valid_index[valid_mask], category] = fold_scores[valid_mask, category]
    thresholds = np.full(len(CATEGORIES), 0.5, dtype=np.float64)
    details = {}
    for category_index, category in enumerate(CATEGORIES):
        mask = np.isfinite(labels[:, category_index]) & np.isfinite(oof[:, category_index])
        y, scores = labels[mask, category_index].astype(np.uint8), oof[mask, category_index]
        if y.size == 0 or np.unique(y).size < 2:
            details[category] = {"threshold": 0.5, "reason": "insufficient_oof_support", "resolved": int(y.size)}
            continue
        candidates = np.unique(np.concatenate(([0.0, 0.5, 1.0], scores, np.nextafter(scores, 1.0))))
        ranked = []
        for threshold in candidates:
            f2, precision = _f_beta(y, scores >= threshold)
            if precision >= config.minimum_precision:
                ranked.append((-f2, -precision, abs(float(threshold) - 0.5), float(threshold)))
        chosen = min(ranked)[-1] if ranked else 0.5
        thresholds[category_index] = chosen
        f2, precision = _f_beta(y, scores >= chosen)
        details[category] = {"threshold": chosen, "oofF2": f2, "oofPrecision": precision, "resolved": int(y.size)}
    return thresholds, {
        "folds": folds, "method": "group_kfold_oof_f2",
        "learner": CustomLogisticRegressionLearner.implementation,
        "durationSeconds": perf_counter() - calibration_started,
        "foldReports": fold_reports, "categories": details,
    }


def _feedback_examples(records: dict) -> list[tuple[str, list[float], str]]:
    processor = TextProcessor()
    examples = []
    for record in records.values():
        labels = [np.nan if record["labels"][category] is None else float(record["labels"][category]) for category in CATEGORIES]
        examples.append((processor.normalize_one(record["payload"]["title"]), labels, record["titleGroup"]))
    return examples


def training_rows(config: LearningConfig, accepted_training: dict) -> tuple[list[str], np.ndarray, list[str]]:
    original = load_partition(config.source_data_directory, "train")
    texts = [item.text for item in original]
    labels = [list(map(float, item.labels)) for item in original]
    groups = [title_group(item.text) for item in original]
    for text, row, group in _feedback_examples(accepted_training):
        texts.append(text); labels.append(row); groups.append(group)
    return texts, np.asarray(labels, dtype=np.float64), groups


def masked_metrics(labels: np.ndarray, predictions: np.ndarray, *, abstentions: np.ndarray | None = None) -> dict:
    if labels.shape != predictions.shape:
        raise ValueError("labels and predictions must have equal shapes")
    mask = np.isfinite(labels)
    per_category = []
    sums = {name: 0 for name in ("tp", "fp", "fn", "tn")}
    for index, category in enumerate(CATEGORIES):
        m = mask[:, index]
        y, p = labels[m, index].astype(bool), predictions[m, index].astype(bool)
        tp = int(np.sum(y & p)); fp = int(np.sum(~y & p)); fn = int(np.sum(y & ~p)); tn = int(np.sum(~y & ~p))
        for name, value in (("tp", tp), ("fp", fp), ("fn", fn), ("tn", tn)): sums[name] += value
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0
        f2 = 5 * tp / (5 * tp + 4 * fn + fp) if 5 * tp + 4 * fn + fp else 0.0
        per_category.append({"category": category, "precision": precision, "recall": recall, "f1": f1, "f2": f2, "support": int(y.sum()), "resolved": int(m.sum())})
    macro = {name: float(np.mean([item[name] for item in per_category])) for name in ("precision", "recall", "f1", "f2")}
    tp, fp, fn = sums["tp"], sums["fp"], sums["fn"]
    micro = {
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        "f2": 5 * tp / (5 * tp + 4 * fn + fp) if 5 * tp + 4 * fn + fp else 0.0,
    }
    resolved = int(mask.sum())
    hamming = float(np.sum((labels[mask].astype(bool)) != predictions[mask].astype(bool)) / resolved) if resolved else 0.0
    fully = mask.all(axis=1)
    exact = float(np.mean(np.all(labels[fully].astype(bool) == predictions[fully].astype(bool), axis=1))) if fully.any() else None
    distribution = {category: int(predictions[:, index].sum()) for index, category in enumerate(CATEGORIES)}
    return {
        "examples": int(labels.shape[0]), "resolvedLabels": resolved, "macro": macro, "micro": micro,
        "categories": per_category, "hammingLoss": hamming, "exactMatchAccuracy": exact,
        "classificationDistribution": distribution,
        "abstentionRate": float(np.mean(abstentions)) if abstentions is not None and len(abstentions) else 0.0,
    }


def _evaluate_bundle(texts, labels, vectorizer, weights, bias, constants, values, thresholds) -> dict:
    start = perf_counter()
    X = vectorizer.transform(texts)
    abstentions = np.asarray(X.getnnz(axis=1) == 0, dtype=bool)
    scores = _score(X, weights, bias, constants, values)
    predictions = scores >= thresholds
    predictions[abstentions] = False
    elapsed = perf_counter() - start
    result = masked_metrics(labels, predictions, abstentions=abstentions)
    result["inferenceLatencySeconds"] = elapsed
    return result


def train_candidate(snapshot: dict, config: LearningConfig, output_root: Path) -> dict:
    started = perf_counter()
    texts, labels, groups = training_rows(config, snapshot["acceptedTraining"])
    thresholds, calibration = calibrate_thresholds(texts, labels, groups, config)
    vectorizer_started = perf_counter()
    vectorizer = _vectorizer(config.max_tfidf_features)
    X = vectorizer.fit_transform(texts)
    vectorizer_seconds = perf_counter() - vectorizer_started
    feature_count = X.shape[1]
    support = {}
    for index, category in enumerate(CATEGORIES):
        mask = np.isfinite(labels[:, index])
        y = labels[mask, index].astype(np.uint8)
        if y.size == 0 or np.unique(y).size < 2:
            raise ValueError(f"category {category} lacks resolved positive and negative training support")
        support[category] = {"resolved": int(y.size), "positive": int(y.sum()), "negative": int(y.size - y.sum())}
    learner_started = perf_counter()
    learner = CustomLogisticRegressionLearner(config=LEARNER_CONFIG).fit(
        X, labels, require_two_classes=True,
    )
    learner_seconds = perf_counter() - learner_started
    state = learner.state
    weights, bias = state.weights, state.bias
    constants, values = state.constant_mask, state.constant_values
    dataset_fingerprint = fingerprint({"texts": texts, "labels": np.where(np.isfinite(labels), labels, None).tolist(), "groups": groups})
    snapshot_suffix = sha256(snapshot["snapshotId"].encode()).hexdigest()[:8]
    version = datetime.now(timezone.utc).strftime("cl-%Y%m%dT%H%M%S-") + dataset_fingerprint[:8] + "-" + snapshot_suffix
    destination = Path(output_root) / version
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=f".{version}.") as temporary_name:
        temporary = Path(temporary_name)
        model_document = {
            "schema_version": 2, "algorithm": "logistic_regression", "categories": CATEGORIES,
            "feature_count": feature_count, "thresholds": thresholds,
            "weights": weights, "bias": bias, "constant_mask": constants, "constant_values": values,
            "diagnostics": tuple(asdict(diagnostic) for diagnostic in state.diagnostics),
        }
        joblib.dump(model_document, temporary / "model.joblib")
        joblib.dump({"version": 1, "preprocessing_mode": "title_only", "configuration": {
            "ngram_range": (1, 2), "min_df": 1, "max_df": 1.0, "max_features": config.max_tfidf_features,
        }, "vectorizer": vectorizer}, temporary / "vectorizer.joblib")
        metadata = {
            "schemaVersion": 2, "modelVersion": version, "categories": list(CATEGORIES),
            "preprocessing": "title_only_v1", "featureCount": feature_count,
            "thresholds": thresholds.tolist(), "trainingConfiguration": {
                "algorithm": "one_vs_rest_logistic_regression",
                "learnerImplementation": CustomLogisticRegressionLearner.implementation,
                "optimizer": "deterministic_full_batch_gradient_descent",
                "learningRate": LEARNER_CONFIG.learning_rate,
                "l2Strength": LEARNER_CONFIG.l2_strength,
                "maxIter": LEARNER_CONFIG.max_iter,
                "tolerance": LEARNER_CONFIG.tol,
                "consecutiveChecks": LEARNER_CONFIG.consecutive_checks,
                "randomState": LEARNER_CONFIG.random_state,
                "weightInitialization": "zeros", "biasInitialization": "zeros",
                "tfidfNgramRange": [1, 2], "maxFeatures": config.max_tfidf_features,
            },
            "datasetFingerprint": dataset_fingerprint, "snapshotId": snapshot["snapshotId"],
            "createdAt": datetime.now(timezone.utc).isoformat(), "support": support,
            "calibration": calibration, "trainingExamples": len(texts),
            "trainingDiagnostics": {
                category: _diagnostic_summary(diagnostic)
                for category, diagnostic in zip(CATEGORIES, state.diagnostics, strict=True)
            },
            "timings": {
                "thresholdCalibrationSeconds": calibration["durationSeconds"],
                "finalVectorizerFitSeconds": vectorizer_seconds,
                "finalLearnerFitSeconds": learner_seconds,
            },
        }
        (temporary / "metadata.json").write_text(json.dumps(metadata, indent=2, sort_keys=True, allow_nan=False) + "\n")
        checksums = {path.name: sha256(path.read_bytes()).hexdigest() for path in temporary.iterdir() if path.is_file()}
        (temporary / "checksums.json").write_text(json.dumps(checksums, indent=2, sort_keys=True) + "\n")
        temporary.replace(destination)
    return {"modelVersion": version, "artifactPath": str(destination), "metadata": metadata, "trainingDurationSeconds": perf_counter() - started}


def load_candidate_bundle(path: Path) -> dict:
    path = Path(path)
    metadata = json.loads((path / "metadata.json").read_text())
    checksums = json.loads((path / "checksums.json").read_text())
    if set(checksums) != {"model.joblib", "vectorizer.joblib", "metadata.json"}:
        raise ValueError("candidate checksum inventory is incomplete")
    if any(sha256((path / name).read_bytes()).hexdigest() != checksum for name, checksum in checksums.items()):
        raise ValueError("candidate artifact checksum mismatch")
    model = joblib.load(path / "model.joblib")
    vectorizer_document = joblib.load(path / "vectorizer.joblib")
    if (
        model.get("schema_version") != 2 or tuple(model.get("categories", ())) != CATEGORIES
        or metadata.get("modelVersion") is None or metadata.get("categories") != list(CATEGORIES)
        or vectorizer_document.get("preprocessing_mode") != "title_only"
        or not isinstance(vectorizer_document.get("vectorizer"), TfidfVectorizer)
    ):
        raise ValueError("candidate artifact is incompatible")
    expected_keys = {
        "schema_version", "algorithm", "categories", "feature_count", "thresholds",
        "weights", "bias", "constant_mask", "constant_values", "diagnostics",
    }
    if set(model) != expected_keys or model["algorithm"] != "logistic_regression":
        raise ValueError("candidate model envelope is incomplete")
    features, categories = model["feature_count"], len(CATEGORIES)
    arrays = {
        "thresholds": (np.asarray(model["thresholds"]), (categories,)),
        "weights": (np.asarray(model["weights"]), (features, categories)),
        "bias": (np.asarray(model["bias"]), (categories,)),
        "constant_mask": (np.asarray(model["constant_mask"]), (categories,)),
        "constant_values": (np.asarray(model["constant_values"]), (categories,)),
    }
    if type(features) is not int or features < 1:
        raise ValueError("candidate feature count is invalid")
    for name, (array, shape) in arrays.items():
        if array.shape != shape or (name != "constant_mask" and not np.isfinite(array).all()):
            raise ValueError(f"candidate {name} is invalid")
    thresholds = arrays["thresholds"][0]
    if np.any((thresholds < 0) | (thresholds > 1)) or not np.isin(arrays["constant_values"][0], (0, 1)).all():
        raise ValueError("candidate thresholds or constant values are invalid")
    if type(model["diagnostics"]) is not tuple or len(model["diagnostics"]) != categories:
        raise ValueError("candidate training diagnostics are invalid")
    training_configuration = metadata.get("trainingConfiguration", {})
    if training_configuration.get("learnerImplementation") != CustomLogisticRegressionLearner.implementation:
        raise ValueError("candidate learner implementation is incompatible")
    vectorizer = vectorizer_document["vectorizer"]
    check_is_fitted(vectorizer, attributes=("vocabulary_", "idf_"))
    if len(vectorizer.vocabulary_) != features or metadata.get("featureCount") != features:
        raise ValueError("candidate vectorizer feature space is incompatible")
    return {"metadata": metadata, "model": model, "vectorizer": vectorizer}


def evaluate_candidate(
    candidate: dict, snapshot: dict, config: LearningConfig,
    current_bundle: Path, current_vectorizer: Path, current_entry: dict | None = None,
) -> dict:
    loaded = load_candidate_bundle(Path(candidate["artifactPath"]))
    model, vectorizer = loaded["model"], loaded["vectorizer"]
    if current_entry is not None and current_entry.get("kind") == "managed":
        current_loaded = load_candidate_bundle(Path(current_entry["artifactPath"]))
        current_model = current_loaded["model"]
        current_runtime = {
            "version": current_loaded["metadata"]["modelVersion"],
            "vectorizer": current_loaded["vectorizer"],
            "weights": current_model["weights"], "bias": current_model["bias"],
            "constant_mask": current_model["constant_mask"], "constant_values": current_model["constant_values"],
            "thresholds": current_model["thresholds"],
        }
    else:
        current = load_artifacts(current_bundle, current_vectorizer)
        current_runtime = {
            "version": current.metadata["experiment_id"], "vectorizer": current.vectorizer,
            "weights": current.model.weights, "bias": current.model.bias,
            "constant_mask": current.model.constant_mask, "constant_values": current.model.constant_values,
            "thresholds": current.model.thresholds,
        }
    heldout = load_partition(config.source_data_directory, "heldout")
    historical_texts = [item.text for item in heldout]
    historical_labels = np.asarray([item.labels for item in heldout], dtype=np.float64)
    evaluation_feedback = _feedback_examples(snapshot["acceptedEvaluation"])
    promotion_texts = [item[0] for item in evaluation_feedback]
    promotion_labels = np.asarray([item[1] for item in evaluation_feedback], dtype=np.float64) if evaluation_feedback else np.empty((0, len(CATEGORIES)))
    candidate_historical = _evaluate_bundle(historical_texts, historical_labels, vectorizer, model["weights"], model["bias"], model["constant_mask"], model["constant_values"], model["thresholds"])
    current_historical = _evaluate_bundle(historical_texts, historical_labels, current_runtime["vectorizer"], current_runtime["weights"], current_runtime["bias"], current_runtime["constant_mask"], current_runtime["constant_values"], current_runtime["thresholds"])
    gates = []
    eligible = True
    if len(promotion_texts):
        candidate_promotion = _evaluate_bundle(promotion_texts, promotion_labels, vectorizer, model["weights"], model["bias"], model["constant_mask"], model["constant_values"], model["thresholds"])
        current_promotion = _evaluate_bundle(promotion_texts, promotion_labels, current_runtime["vectorizer"], current_runtime["weights"], current_runtime["bias"], current_runtime["constant_mask"], current_runtime["constant_values"], current_runtime["thresholds"])
    else:
        candidate_promotion = masked_metrics(promotion_labels, np.zeros_like(promotion_labels, dtype=bool))
        current_promotion = candidate_promotion
    def gate(name, passed, detail):
        nonlocal eligible
        gates.append({"name": name, "passed": bool(passed), "detail": detail})
        eligible = eligible and bool(passed)
    support_ok = len(promotion_texts) >= config.minimum_promotion_examples and candidate_promotion["resolvedLabels"] >= config.minimum_promotion_resolved_labels
    gate("minimum_evaluation_support", support_ok, {"examples": len(promotion_texts), "resolvedLabels": candidate_promotion["resolvedLabels"]})
    gate("macro_f2_improvement", candidate_promotion["macro"]["f2"] - current_promotion["macro"]["f2"] >= config.promotion_macro_f2_improvement, {})
    gate("macro_precision_regression", candidate_promotion["macro"]["precision"] - current_promotion["macro"]["precision"] >= -config.promotion_max_precision_regression, {})
    supported_regressions = []
    for candidate_row, current_row in zip(candidate_promotion["categories"], current_promotion["categories"], strict=True):
        if candidate_row["support"] >= 5 and candidate_row["f2"] - current_row["f2"] < -config.promotion_max_category_f2_regression:
            supported_regressions.append(candidate_row["category"])
    gate("category_regressions", not supported_regressions, {"regressions": supported_regressions})
    gate("historical_macro_f2", candidate_historical["macro"]["f2"] - current_historical["macro"]["f2"] >= -config.historical_max_macro_f2_regression, {})
    report = {
        "schemaVersion": 1, "currentModelVersion": current_runtime["version"],
        "candidateModelVersion": candidate["modelVersion"],
        "evaluationFingerprints": {"historical": fingerprint([(item.record_id, item.labels) for item in heldout]), "promotion": fingerprint(snapshot["acceptedEvaluation"])},
        "historical": {"current": current_historical, "candidate": candidate_historical},
        "promotion": {"current": current_promotion, "candidate": candidate_promotion},
        "gates": gates, "promotionEligible": eligible,
        "outcome": "promotion_eligible" if eligible else "insufficient_evaluation" if not support_ok else "rejected",
        "limitations": ["Promotion feedback is actively selected and may not represent production prevalence.", "No statistical certainty is claimed for small category supports."],
    }
    report_path = Path(candidate["artifactPath"]) / "evaluation_report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    return report

