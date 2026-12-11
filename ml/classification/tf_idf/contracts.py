from collections.abc import Sequence
from typing import Protocol, runtime_checkable


@runtime_checkable
class FeatureMatrix(Protocol):
    """The minimal matrix shape shared by feature and model boundaries."""

    @property
    def shape(self) -> tuple[int, int]: ...


@runtime_checkable
class FeatureTransformer(Protocol):
    """Transforms normalized role text into model-ready features."""

    def transform_batch(
        self,
        normalized_roles: Sequence[str],
        /,
    ) -> FeatureMatrix: ...
