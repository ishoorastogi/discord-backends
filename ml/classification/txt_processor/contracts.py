from collections.abc import Sequence
from typing import Protocol, runtime_checkable


@runtime_checkable
class TextProcessor(Protocol):
    """Normalizes raw internship role text without knowing its consumer."""

    def normalize_batch(self, roles: Sequence[str], /) -> Sequence[str]: ...
