"""Stable title and candidate identities without embedding dependencies."""

from hashlib import sha256
from difflib import SequenceMatcher
import json

from ml.classification.txt_processor.processor import TextProcessor


def normalized_title(title: str) -> str:
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title must be a nonempty string")
    return TextProcessor().normalize_one(title)


def title_group(title: str) -> str:
    normalized = normalized_title(title)
    noise = {"intern", "internship", "co", "op", "summer", "spring", "fall", "winter"}
    tokens = [
        token for token in normalized.split()
        if token not in noise and not (len(token) == 4 and token.isdigit())
    ]
    conservative_key = " ".join(tokens) or normalized
    return sha256(conservative_key.encode("utf-8")).hexdigest()


def candidate_identity(internship_id: str, title: str) -> str:
    if not isinstance(internship_id, str) or not internship_id:
        raise ValueError("internship id must be a nonempty string")
    payload = json.dumps([internship_id, normalized_title(title)], separators=(",", ":"))
    return sha256(payload.encode("utf-8")).hexdigest()


def near_duplicate(left: str, right: str, *, threshold: float = 0.94) -> bool:
    """Conservative optional lexical near-duplicate check."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be in [0, 1]")
    a, b = normalized_title(left), normalized_title(right)
    return a == b or SequenceMatcher(None, a, b, autojunk=False).ratio() >= threshold

