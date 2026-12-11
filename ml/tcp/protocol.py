import json
from typing import Any


class ProtocolError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _reject_constant(value: str) -> None:
    raise ValueError(f"nonstandard numeric value {value}")


def decode_message(payload: bytes) -> object:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ProtocolError("INVALID_ENCODING", "Request must use valid UTF-8.") from error
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except (RecursionError, ValueError) as error:
        raise ProtocolError("INVALID_JSON", "Request must contain valid JSON.") from error


def encode_message(message: dict[str, Any]) -> bytes:
    try:
        return json.dumps(
            message,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ProtocolError("INTERNAL_SERVICE_ERROR", "Response is not JSON-compatible.") from error
