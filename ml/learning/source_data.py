"""Verified immutable academic training and held-out partitions."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from ml.classification.models.categories import CATEGORIES


EXPECTED = {
    "train_records.json": "52f6f7d9d3f4c79dafde325195e5087edf31a9263edc65a673eb56d67c2817be",
    "train_labels.json": "f27443663b3ce29778064fc2c5e313aafe0b5961d72a057eef1098c43afafaab",
    "heldout_records.json": "a3b6e26bf4642e7e1a3b4775e13744c7769b4e4ad5c6f0eb4a344b0088f01261",
    "heldout_labels.json": "fbc1507bfb43ae4e62567bcca5aef7868997e1839999e6c0db8361b9aa5c4f4c",
}


@dataclass(frozen=True, slots=True)
class SourceExample:
    record_id: str
    text: str
    labels: tuple[int, ...]


class SourceDataError(RuntimeError):
    pass


def _read(path: Path):
    try:
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != EXPECTED[path.name]:
            raise SourceDataError(f"immutable source checksum mismatch: {path.name}")
        return json.loads(raw)
    except SourceDataError:
        raise
    except (OSError, UnicodeError, ValueError) as error:
        raise SourceDataError(f"could not read immutable source {path.name}: {error}") from error


def load_partition(directory: Path, split: str) -> tuple[SourceExample, ...]:
    if split not in {"train", "heldout"}:
        raise ValueError("split must be train or heldout")
    records = _read(Path(directory) / f"{split}_records.json")
    labels_document = _read(Path(directory) / f"{split}_labels.json")
    labels = labels_document.get("records")
    if (
        type(records) is not list or type(labels) is not dict
        or tuple(labels_document.get("categories", ())) != CATEGORIES
        or len(records) != len(labels)
        or len(records) != (348 if split == "train" else 87)
    ):
        raise SourceDataError(f"invalid immutable {split} partition")
    examples = []
    for item in records:
        key = item.get("record_key") if type(item) is dict else None
        label = labels.get(key) if key is not None else None
        vector = label.get("label_vector") if type(label) is dict else None
        text = item.get("processed_text") if type(item) is dict else None
        if (
            not isinstance(key, str) or not isinstance(text, str)
            or type(vector) is not list or len(vector) != len(CATEGORIES)
            or any(value not in (0, 1) for value in vector)
        ):
            raise SourceDataError(f"invalid immutable {split} record")
        examples.append(SourceExample(key, text, tuple(vector)))
    return tuple(examples)

