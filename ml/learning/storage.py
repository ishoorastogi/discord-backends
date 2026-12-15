"""Durable, versioned JSON state with atomic replacement and backup recovery."""

from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Iterator


SCHEMA_VERSION = 1


class StateCorruptionError(RuntimeError):
    pass


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def fingerprint(value: object) -> str:
    return sha256(canonical_bytes(value)).hexdigest()


def initial_state(enabled: bool) -> dict:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "enabled": enabled,
        "reservations": {}, "rawFeedback": {}, "acceptedTraining": {},
        "acceptedEvaluation": {}, "rejectedFeedback": {}, "pendingReview": {},
        "partitionAssignments": {}, "snapshots": {}, "jobs": {}, "events": [],
        "evaluationReports": {},
        "registry": {"activeModel": None, "previousModels": [], "models": {}, "activationHistory": [], "rollbackHistory": []},
        "orchestration": {"lastAttemptAt": None, "lastAttemptSequence": 0, "currentJob": None, "pendingTrigger": False},
        "lastTrainingResult": None, "lastPromotionResult": None, "lastRollbackResult": None,
        "eventSequence": 0,
    }


class AtomicJSONStore:
    def __init__(self, directory: Path, *, enabled_default: bool = False) -> None:
        self.directory = Path(directory)
        self.path = self.directory / "state.json"
        self.backup_path = self.directory / "state.backup.json"
        self._lock = RLock()
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self._state = self._read(self.path)
        else:
            self._state = initial_state(enabled_default)
            self._write(self._state, create_backup=False)

    @staticmethod
    def _validate(value: object) -> dict:
        if type(value) is not dict or value.get("schemaVersion") != SCHEMA_VERSION:
            raise StateCorruptionError("unsupported or invalid learning state schema")
        required = set(initial_state(False))
        if set(value) != required:
            raise StateCorruptionError("learning state contains missing or unexpected fields")
        return value

    def _read(self, path: Path) -> dict:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return self._validate(value)
        except StateCorruptionError:
            raise
        except (OSError, UnicodeError, ValueError) as error:
            raise StateCorruptionError(f"could not read learning state: {error}") from error

    def _write(self, value: dict, *, create_backup: bool = True) -> None:
        self._validate(value)
        payload = canonical_bytes(value) + b"\n"
        if create_backup and self.path.exists():
            shutil.copyfile(self.path, self.backup_path)
        with NamedTemporaryFile("wb", dir=self.directory, prefix=".state.", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            temporary.replace(self.path)
            directory_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            temporary.unlink(missing_ok=True)

    def snapshot(self) -> dict:
        with self._lock:
            return deepcopy(self._state)

    @contextmanager
    def transaction(self) -> Iterator[dict]:
        with self._lock:
            working = deepcopy(self._state)
            yield working
            self._write(working)
            self._state = working

    def recover_backup(self) -> None:
        with self._lock:
            recovered = self._read(self.backup_path)
            self._write(recovered, create_backup=False)
            self._state = recovered

