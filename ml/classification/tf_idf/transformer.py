from collections.abc import Sequence

import numpy as np
from scipy.sparse import csr_matrix, isspmatrix_csr
from sklearn.feature_extraction.text import TfidfVectorizer


class FrozenTfidfTransformer:
    """Inference-only adapter around a verified, fitted TF-IDF vectorizer."""

    def __init__(self, vectorizer: TfidfVectorizer, *, feature_count: int) -> None:
        if not isinstance(vectorizer, TfidfVectorizer):
            raise TypeError("vectorizer must be a TfidfVectorizer")
        if type(feature_count) is not int or feature_count < 1:
            raise ValueError("feature_count must be a positive integer")
        self._vectorizer = vectorizer
        self._feature_count = feature_count

    @property
    def feature_count(self) -> int:
        return self._feature_count

    @property
    def feature_names(self) -> tuple[str, ...]:
        return tuple(self._vectorizer.get_feature_names_out().tolist())

    def transform_batch(self, normalized_roles: Sequence[str], /) -> csr_matrix:
        if (
            isinstance(normalized_roles, (str, bytes, bytearray))
            or not isinstance(normalized_roles, Sequence)
        ):
            raise TypeError("normalized_roles must be a sequence of strings")
        for index, role in enumerate(normalized_roles):
            if not isinstance(role, str):
                raise TypeError(f"normalized role at index {index} must be a string")
        if not normalized_roles:
            return csr_matrix((0, self.feature_count), dtype=np.float64)
        features = self._vectorizer.transform(normalized_roles)
        if not isspmatrix_csr(features):
            features = csr_matrix(features)
        if features.shape[1] != self.feature_count:
            raise ValueError("vectorizer returned an incompatible feature width")
        return features

    def transform_one(self, normalized_role: str, /) -> csr_matrix:
        return self.transform_batch((normalized_role,))
