from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import sys
from types import MappingProxyType

import joblib
import numpy as np
from numpy.typing import NDArray
from sklearn.exceptions import NotFittedError
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.utils.validation import check_is_fitted

from ml.classification.models.categories import CATEGORIES


EXPECTED_EXPERIMENT_ID = "phase9-stage5-20261130"
EXPECTED_MODEL_ID = "logistic_regression"
EXPECTED_FEATURE_COUNT = 850
EXPECTED_TRAINING_RECORD_COUNT = 348
EXPECTED_DATASET_FINGERPRINT = (
    "87b69eb6186c1a2b133eda5a90c0572fa7575d016ca59b1dc4dacf40248c6817"
)
EXPECTED_VECTORIZER_SHA256 = (
    "bf48b652da391019a34e7efcb32d549f1559d40e4bc0072b23fcbdc4622cbc2d"
)
EXPECTED_BUNDLE_CHECKSUM_SHA256 = (
    "3e212f243ef026c647f87d851e1d51bf00e197ca9451628a196a70363318229a"
)
EXPECTED_BUNDLE_CHECKSUMS = MappingProxyType({
    "hyperparameters.json": "9f2eacaf7a02948926f542690f416be1a2523f1f4849eed1153bc3d87fb12e69",
    "metadata.json": "6625f9342a00ee29cec331998f561280a7840da39acea415cc3c613a2c7cc4c6",
    "model.joblib": "bb65ec115ba243f153a557f8df9b9c6ab05be915a31f23cce5006dce8d510b26",
    "provenance.json": "68c5ce826c50f02cffd52b26265ff80378035e7006d441872a1d28c1a4daabb3",
    "thresholds.json": "60dd9fac1d3f93d4715de44a8cb3154eae898188dcb5c0c3e83317c528f7075a",
    "training_predictions.npz": "05589472b76154ee9d26179577e39f3f403e1a29817603208accdb103a6a7943",
    "training_report.json": "2bacd7de2958f6fd156f2fe3a62daa7176f3e214afb4b0b0d5e666af88c1262c",
})
SUPPORTED_DEPENDENCIES = MappingProxyType({
    "numpy": frozenset({"2.2.6", "2.5.5"}),
    "scipy": frozenset({"1.18.1"}),
    "scikit-learn": frozenset({"1.9.1"}),
    "joblib": frozenset({"1.6.0"}),
})


class ArtifactVerificationError(RuntimeError):
    """A production artifact is missing, corrupt, unsafe, or incompatible."""


@dataclass(frozen=True, slots=True)
class LogisticRegressionState:
    categories: tuple[str, ...]
    thresholds: NDArray[np.float64]
    weights: NDArray[np.float64]
    bias: NDArray[np.float64]
    constant_mask: NDArray[np.bool_]
    constant_values: NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class LoadedArtifacts:
    model: LogisticRegressionState
    vectorizer: TfidfVectorizer
    metadata: dict
    provenance: dict


def file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_runtime_dependencies() -> None:
    if sys.version_info[:2] != (3, 12):
        raise ArtifactVerificationError(
            f"Python 3.12 is required; found {sys.version_info.major}.{sys.version_info.minor}"
        )
    for package, supported in SUPPORTED_DEPENDENCIES.items():
        try:
            actual = version(package)
        except PackageNotFoundError as error:
            raise ArtifactVerificationError(f"required dependency is missing: {package}") from error
        if actual not in supported:
            raise ArtifactVerificationError(
                f"unsupported {package} version {actual}; verified versions are "
                f"{', '.join(sorted(supported))}"
            )


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise ArtifactVerificationError(f"could not read {path.name}: {error}") from error
    if type(value) is not dict:
        raise ArtifactVerificationError(f"{path.name} must contain a JSON object")
    return value


def _verify_regular_file(path: Path) -> None:
    if not path.is_file() or path.is_symlink():
        raise ArtifactVerificationError(f"missing or unsafe artifact: {path}")


def _verify_bundle(bundle: Path) -> tuple[dict, dict, dict, dict]:
    if not bundle.is_dir() or bundle.is_symlink():
        raise ArtifactVerificationError(f"missing or unsafe model bundle: {bundle}")
    expected_files = {*EXPECTED_BUNDLE_CHECKSUMS, "checksums.json"}
    actual_files = {entry.name for entry in bundle.iterdir()}
    if actual_files != expected_files:
        raise ArtifactVerificationError("model bundle contains missing or unexpected files")
    for name in expected_files:
        _verify_regular_file(bundle / name)

    checksum_path = bundle / "checksums.json"
    if file_sha256(checksum_path) != EXPECTED_BUNDLE_CHECKSUM_SHA256:
        raise ArtifactVerificationError("trusted checksum inventory does not match")
    recorded = _read_json(checksum_path)
    if recorded != EXPECTED_BUNDLE_CHECKSUMS:
        raise ArtifactVerificationError("bundle checksum inventory is incompatible")
    for name, expected in EXPECTED_BUNDLE_CHECKSUMS.items():
        if file_sha256(bundle / name) != expected:
            raise ArtifactVerificationError(f"checksum mismatch for {name}")

    metadata = _read_json(bundle / "metadata.json")
    thresholds = _read_json(bundle / "thresholds.json")
    hyperparameters = _read_json(bundle / "hyperparameters.json")
    provenance = _read_json(bundle / "provenance.json")
    categories = list(CATEGORIES)
    if (
        metadata.get("schema_version") != 1
        or metadata.get("model_format_version") != 1
        or metadata.get("model_id") != EXPECTED_MODEL_ID
        or metadata.get("experiment_id") != EXPECTED_EXPERIMENT_ID
        or metadata.get("dataset_fingerprint") != EXPECTED_DATASET_FINGERPRINT
        or metadata.get("feature_count") != EXPECTED_FEATURE_COUNT
        or metadata.get("training_record_count") != EXPECTED_TRAINING_RECORD_COUNT
        or metadata.get("categories") != categories
        or metadata.get("vectorizer", {}).get("sha256") != EXPECTED_VECTORIZER_SHA256
        or metadata.get("vectorizer", {}).get("preprocessing_mode") != "title_only"
        or metadata.get("vectorizer", {}).get("must_not_refit") is not True
        or thresholds.get("categories") != categories
        or hyperparameters.get("model_id") != EXPECTED_MODEL_ID
        or provenance.get("dataset_fingerprint") != EXPECTED_DATASET_FINGERPRINT
    ):
        raise ArtifactVerificationError("model bundle identity or schema is incompatible")
    persisted_thresholds = thresholds.get("thresholds")
    if (
        type(persisted_thresholds) is not list
        or len(persisted_thresholds) != len(CATEGORIES)
        or metadata.get("configuration", {}).get("thresholds") != persisted_thresholds
        or hyperparameters.get("thresholds") != persisted_thresholds
        or metadata.get("configuration", {}).get("settings")
        != hyperparameters.get("settings")
        or metadata.get("configuration", {}).get("reject_zero_training_rows")
        != hyperparameters.get("reject_zero_training_rows")
    ):
        raise ArtifactVerificationError("persisted thresholds or configuration are incompatible")
    return metadata, thresholds, hyperparameters, provenance


def _load_model(
    path: Path, thresholds: dict, hyperparameters: dict
) -> LogisticRegressionState:
    try:
        document = joblib.load(path)
    except Exception as error:
        raise ArtifactVerificationError(f"could not deserialize model state: {error}") from error
    expected_keys = {
        "schema_version",
        "algorithm",
        "categories",
        "feature_count",
        "thresholds",
        "configuration",
        "state",
    }
    if (
        type(document) is not dict
        or set(document) != expected_keys
        or document.get("schema_version") != 1
        or document.get("algorithm") != EXPECTED_MODEL_ID
        or document.get("categories") != CATEGORIES
        or document.get("feature_count") != EXPECTED_FEATURE_COUNT
        or document.get("thresholds") != thresholds["thresholds"]
        or document.get("configuration")
        != {
            "optimization": hyperparameters["settings"],
            "reject_zero_training_rows": hyperparameters["reject_zero_training_rows"],
        }
        or type(document.get("state")) is not dict
    ):
        raise ArtifactVerificationError("persisted model envelope is incompatible")
    state = document["state"]
    if set(state) != {
        "weights",
        "bias",
        "constant_mask",
        "constant_values",
        "diagnostics",
    }:
        raise ArtifactVerificationError("persisted model state is incomplete")

    def require_array(name: str, shape: tuple[int, ...], dtype) -> np.ndarray:
        value = state[name]
        if (
            type(value) is not np.ndarray
            or value.shape != shape
            or value.dtype != dtype
            or not np.isfinite(value).all()
        ):
            raise ArtifactVerificationError(f"invalid persisted {name}")
        return value

    category_count = len(CATEGORIES)
    weights = require_array("weights", (EXPECTED_FEATURE_COUNT, category_count), np.float64)
    bias = require_array("bias", (category_count,), np.float64)
    constant_mask = require_array("constant_mask", (category_count,), np.bool_)
    constant_values = require_array("constant_values", (category_count,), np.float64)
    if (
        not np.isin(constant_values, (0, 1)).all()
        or constant_values[~constant_mask].any()
        or weights[:, constant_mask].any()
        or bias[constant_mask].any()
        or type(state["diagnostics"]) is not tuple
        or len(state["diagnostics"]) != category_count
    ):
        raise ArtifactVerificationError("persisted constant-category state is inconsistent")
    threshold_array = np.asarray(document["thresholds"], dtype=np.float64)
    for array in (threshold_array, weights, bias, constant_mask, constant_values):
        array.flags.writeable = False
    return LogisticRegressionState(
        CATEGORIES,
        threshold_array,
        weights,
        bias,
        constant_mask,
        constant_values,
    )


def _load_vectorizer(path: Path) -> TfidfVectorizer:
    _verify_regular_file(path)
    if file_sha256(path) != EXPECTED_VECTORIZER_SHA256:
        raise ArtifactVerificationError("vectorizer checksum mismatch")
    try:
        document = joblib.load(path)
    except Exception as error:
        raise ArtifactVerificationError(f"could not deserialize vectorizer: {error}") from error
    if (
        type(document) is not dict
        or set(document) != {"version", "preprocessing_mode", "configuration", "vectorizer"}
        or document.get("version") != 1
        or document.get("preprocessing_mode") != "title_only"
        or not isinstance(document.get("vectorizer"), TfidfVectorizer)
    ):
        raise ArtifactVerificationError("vectorizer envelope is incompatible")
    vectorizer = document["vectorizer"]
    params = vectorizer.get_params()
    expected_configuration = {
        key: params[key] for key in ("ngram_range", "min_df", "max_df", "max_features")
    }
    if document["configuration"] != expected_configuration:
        raise ArtifactVerificationError("vectorizer configuration is inconsistent")
    try:
        check_is_fitted(vectorizer, attributes=("vocabulary_", "idf_"))
    except NotFittedError as error:
        raise ArtifactVerificationError("vectorizer is not fitted") from error
    if (
        len(vectorizer.vocabulary_) != EXPECTED_FEATURE_COUNT
        or vectorizer.idf_.shape != (EXPECTED_FEATURE_COUNT,)
        or len(vectorizer.get_feature_names_out()) != EXPECTED_FEATURE_COUNT
    ):
        raise ArtifactVerificationError("vectorizer feature space is incompatible")
    return vectorizer


def load_artifacts(model_bundle: Path, vectorizer_path: Path) -> LoadedArtifacts:
    """Verify trusted bytes and compatibility before constructing runtime state."""
    verify_runtime_dependencies()
    metadata, thresholds, hyperparameters, provenance = _verify_bundle(model_bundle)
    vectorizer = _load_vectorizer(vectorizer_path)
    model = _load_model(model_bundle / "model.joblib", thresholds, hyperparameters)
    return LoadedArtifacts(model, vectorizer, metadata, provenance)
