import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix, issparse


def validate_features(features, *, expected_features: int) -> csr_matrix | NDArray[np.number]:
    if not isinstance(features, np.ndarray) and not issparse(features):
        raise TypeError("features must be a NumPy array or SciPy sparse matrix")
    if features.ndim != 2:
        raise ValueError("features must be two-dimensional")
    if features.shape[1] != expected_features:
        raise ValueError(
            f"expected {expected_features} feature columns, received {features.shape[1]}"
        )
    if features.dtype.kind not in "iuf":
        raise TypeError("features must contain real numeric values")
    validated = csr_matrix(features) if issparse(features) else np.asarray(features)
    values = validated.data if isinstance(validated, csr_matrix) else validated
    if not np.isfinite(values).all():
        raise ValueError("features must contain only finite values")
    return validated


def zero_feature_rows(features) -> NDArray[np.bool_]:
    if isinstance(features, csr_matrix):
        canonical = features.copy()
        canonical.sum_duplicates()
        canonical.eliminate_zeros()
        return np.asarray(canonical.getnnz(axis=1) == 0, dtype=np.bool_)
    return ~np.any(features != 0, axis=1)
