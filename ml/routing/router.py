from collections.abc import Mapping

from ml.routing.contracts import RequestError, RequestHandler, Response


def error_response(
    tag: str | None,
    code: str,
    message: str,
    *,
    record_index: int | None = None,
) -> Response:
    error: dict[str, object] = {"code": code, "message": message}
    if record_index is not None:
        error["recordIndex"] = record_index
    return {"tag": tag, "success": False, "error": error}


class Router:
    """Transport-independent strict-envelope dispatcher."""

    def __init__(self, handlers: Mapping[str, RequestHandler]) -> None:
        if not handlers:
            raise ValueError("at least one request handler is required")
        copied = dict(handlers)
        if any(not isinstance(tag, str) or not tag for tag in copied):
            raise ValueError("handler tags must be nonempty strings")
        if any(not isinstance(handler, RequestHandler) for handler in copied.values()):
            raise TypeError("handlers must implement RequestHandler")
        self._handlers = copied

    async def route(self, request: object, /) -> Response:
        tag = request.get("tag") if isinstance(request, dict) else None
        response_tag = tag if isinstance(tag, str) and tag else None
        if (
            type(request) is not dict
            or set(request) != {"tag", "data"}
            or response_tag is None
        ):
            return error_response(
                response_tag,
                "INVALID_REQUEST",
                "Request must contain exactly a nonempty tag and data.",
            )
        handler = self._handlers.get(response_tag)
        if handler is None:
            return error_response(response_tag, "UNKNOWN_TAG", "Unknown request tag.")
        try:
            return await handler.handle(request["data"])
        except RequestError as error:
            return error_response(
                response_tag,
                error.code,
                error.message,
                record_index=error.record_index,
            )
        except Exception:
            return error_response(
                response_tag,
                "INTERNAL_SERVICE_ERROR",
                "The request could not be completed.",
            )
