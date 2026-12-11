from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ml.classification.results.contracts import ClassificationBatch, ClassificationResult


@dataclass(frozen=True, slots=True)
class InternshipRecord:
    id: str
    company: str
    role: str
    location: str
    locations: list[str]
    applicationUrl: str
    datePosted: int

    def __post_init__(self) -> None:
        string_fields = ("id", "company", "role", "location", "applicationUrl")
        for name in string_fields:
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"{name} must be a string")
        if not isinstance(self.locations, list) or any(
            not isinstance(location, str) for location in self.locations
        ):
            raise TypeError("locations must be a list of strings")
        if type(self.datePosted) is not int:
            raise TypeError("datePosted must be an integer")


@runtime_checkable
class ClassificationService(Protocol):
    """Classifies records in order, using only each record's role as input."""

    def classify_batch(
        self,
        internships: Sequence[InternshipRecord],
        /,
    ) -> ClassificationBatch: ...

    def classify_one(self, internship: InternshipRecord, /) -> ClassificationResult: ...
