"""Cosine-similarity helpers for comparing resumes with internships."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
import math
import re
from typing import TypeVar


_IGNORED_FIELDS = {
    "application_url",
    "company",
    "date",
    "date_posted",
    "duration",
    "duration_months",
    "id",
    "job_id",
    "location",
    "locations",
    "raw_string",
    "scrape_error",
}
_TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:[+#.][a-z0-9+#.]*)*")
_Resume = TypeVar("_Resume")


def _object_data(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    return value


def _tokens(value: object) -> list[str]:
    words: list[str] = []

    def collect(item: object, field_name: str | None = None) -> None:
        if field_name in _IGNORED_FIELDS:
            return

        item = _object_data(item)
        if isinstance(item, Mapping):
            for key, nested_value in item.items():
                collect(nested_value, str(key).lower())
        elif isinstance(item, (list, tuple, set)):
            for nested_value in item:
                collect(nested_value)
        elif isinstance(item, str):
            words.extend(_TOKEN_PATTERN.findall(item.lower()))

    collect(value)
    return words


def cosine_similarity(first: object, second: object) -> float:
    """Return term-frequency cosine similarity for two structured objects."""
    first_counts = Counter(_tokens(first))
    second_counts = Counter(_tokens(second))
    if not first_counts or not second_counts:
        return 0.0

    dot_product = sum(
        count * second_counts.get(token, 0)
        for token, count in first_counts.items()
    )
    first_norm = math.sqrt(sum(count * count for count in first_counts.values()))
    second_norm = math.sqrt(sum(count * count for count in second_counts.values()))
    return dot_product / (first_norm * second_norm)


def rank_resumes(internship: object, resumes: list[_Resume]) -> list[tuple[_Resume, float]]:
    """Rank resumes from highest to lowest similarity with an internship."""
    if not resumes:
        raise ValueError("resumes must contain at least one item")

    ranked = [
        (resume, cosine_similarity(internship, resume))
        for resume in resumes
    ]
    return sorted(ranked, key=lambda result: result[1], reverse=True)


def best_match(internship: object, resumes: list[_Resume]) -> tuple[_Resume, float]:
    """Return the highest-scoring resume and its similarity score."""
    return rank_resumes(internship, resumes)[0]
