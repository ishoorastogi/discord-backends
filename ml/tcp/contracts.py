from typing import Protocol, runtime_checkable

from ml.routing.contracts import Response


@runtime_checkable
class MessageRouter(Protocol):
    async def route(self, request: object, /) -> Response: ...
