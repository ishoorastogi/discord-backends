from dataclasses import dataclass
from ipaddress import ip_address
from math import isfinite
import os
from pathlib import Path


_ML_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_BUNDLE = _ML_ROOT / "artifact" / "data" / "logistic_regression"
_DEFAULT_VECTORIZER = _ML_ROOT / "artifact" / "data" / "vectorizer.joblib"
_MIB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class ServiceConfig:
    model_bundle_path: Path = _DEFAULT_BUNDLE
    vectorizer_path: Path = _DEFAULT_VECTORIZER
    max_batch_size: int = 10_000
    bind_address: str = "127.0.0.1"
    port: int = 8765
    max_request_size: int = 16 * _MIB
    max_response_size: int = 16 * _MIB
    max_connections: int = 32
    max_inference_operations: int = 1
    read_timeout: float = 30.0
    write_timeout: float = 30.0
    request_timeout: float = 120.0
    shutdown_timeout: float = 10.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "model_bundle_path", Path(self.model_bundle_path))
        object.__setattr__(self, "vectorizer_path", Path(self.vectorizer_path))
        integer_fields = (
            "max_batch_size",
            "max_request_size",
            "max_response_size",
            "max_connections",
            "max_inference_operations",
        )
        for name in integer_fields:
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.port) is not int or not 0 <= self.port <= 65_535:
            raise ValueError("port must be an integer from 0 through 65535")
        if not isinstance(self.bind_address, str) or not self.bind_address:
            raise ValueError("bind_address must be a loopback address")
        try:
            loopback = self.bind_address == "localhost" or ip_address(self.bind_address).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError("bind_address must be a loopback address")
        for name in ("read_timeout", "write_timeout", "request_timeout", "shutdown_timeout"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a finite positive number")
            converted = float(value)
            if not isfinite(converted) or converted <= 0:
                raise ValueError(f"{name} must be a finite positive number")
            object.__setattr__(self, name, converted)

    @classmethod
    def from_environment(cls) -> "ServiceConfig":
        """Read operational paths and batch limits; scientific settings remain artifacts."""
        maximum = os.environ.get("ML_MAX_BATCH_SIZE")
        return cls(
            model_bundle_path=Path(os.environ.get("ML_MODEL_BUNDLE", _DEFAULT_BUNDLE)),
            vectorizer_path=Path(os.environ.get("ML_VECTORIZER", _DEFAULT_VECTORIZER)),
            max_batch_size=int(maximum) if maximum is not None else 10_000,
            bind_address=os.environ.get("ML_BIND_ADDRESS", "127.0.0.1"),
            port=int(os.environ.get("ML_PORT", "8765")),
            max_request_size=int(os.environ.get("ML_MAX_REQUEST_SIZE", str(16 * _MIB))),
            max_response_size=int(os.environ.get("ML_MAX_RESPONSE_SIZE", str(16 * _MIB))),
            max_connections=int(os.environ.get("ML_MAX_CONNECTIONS", "32")),
            max_inference_operations=int(
                os.environ.get("ML_MAX_INFERENCE_OPERATIONS", "1")
            ),
            read_timeout=float(os.environ.get("ML_READ_TIMEOUT", "30")),
            write_timeout=float(os.environ.get("ML_WRITE_TIMEOUT", "30")),
            request_timeout=float(os.environ.get("ML_REQUEST_TIMEOUT", "120")),
            shutdown_timeout=float(os.environ.get("ML_SHUTDOWN_TIMEOUT", "10")),
        )
