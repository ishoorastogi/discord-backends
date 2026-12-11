from typing import Any, Protocol, TypeAlias, runtime_checkable


Response: TypeAlias = dict[str, Any]


class RequestError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        record_index: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.record_index = record_index


@runtime_checkable
class RequestHandler(Protocol):
    async def handle(self, data: object, /) -> Response: ...


@runtime_checkable
class RequestRouter(Protocol):
    async def route(self, request: object, /) -> Response: ...
