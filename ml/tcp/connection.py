import asyncio
import logging
from time import monotonic

from ml.config.settings import ServiceConfig
from ml.routing.router import error_response
from ml.tcp.contracts import MessageRouter
from ml.tcp.framing import (
    ConnectionClosed,
    FrameError,
    read_frame,
    write_frame,
)
from ml.tcp.protocol import ProtocolError, decode_message, encode_message


class ClientConnection:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        router: MessageRouter,
        config: ServiceConfig,
        logger: logging.Logger,
        shutdown_requested: asyncio.Event,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._router = router
        self._config = config
        self._logger = logger
        self._shutdown_requested = shutdown_requested

    async def _read_request_frame(self) -> bytes:
        read = asyncio.create_task(
            read_frame(
                self._reader,
                max_size=self._config.max_request_size,
                timeout=self._config.read_timeout,
                allow_idle=True,
            )
        )
        shutdown = asyncio.create_task(self._shutdown_requested.wait())
        try:
            done, _pending = await asyncio.wait(
                (read, shutdown),
                return_when=asyncio.FIRST_COMPLETED,
            )
        except asyncio.CancelledError:
            read.cancel()
            shutdown.cancel()
            await asyncio.gather(read, shutdown, return_exceptions=True)
            raise
        if shutdown in done:
            read.cancel()
            await asyncio.gather(read, return_exceptions=True)
            raise ConnectionClosed
        shutdown.cancel()
        await asyncio.gather(shutdown, return_exceptions=True)
        return await read

    async def _respond(self, response: dict) -> None:
        payload = encode_message(response)
        try:
            await write_frame(
                self._writer,
                payload,
                max_size=self._config.max_response_size,
                timeout=self._config.write_timeout,
            )
        except FrameError as error:
            if error.code != "OVERSIZED_MESSAGE":
                raise
            fallback = encode_message(
                error_response(
                    None,
                    "OVERSIZED_RESPONSE",
                    "Response exceeds the configured size limit.",
                )
            )
            await write_frame(
                self._writer,
                fallback,
                max_size=self._config.max_response_size,
                timeout=self._config.write_timeout,
            )
            raise

    async def run(self) -> None:
        while True:
            try:
                payload = await self._read_request_frame()
            except ConnectionClosed:
                return
            except FrameError as error:
                if self._writer.is_closing():
                    return
                self._logger.warning("TCP framing failure error_code=%s", error.code)
                try:
                    await self._respond(error_response(None, error.code, error.message))
                except (ConnectionError, FrameError, OSError, ProtocolError):
                    pass
                return

            started = monotonic()
            tag: str | None = None
            batch_size: int | None = None
            try:
                request = decode_message(payload)
                if isinstance(request, dict) and isinstance(request.get("tag"), str):
                    tag = request["tag"]
                    if tag == "internship" and isinstance(request.get("data"), list):
                        batch_size = len(request["data"])
                try:
                    response = await asyncio.wait_for(
                        self._router.route(request),
                        timeout=self._config.request_timeout,
                    )
                except TimeoutError:
                    response = error_response(
                        tag,
                        "REQUEST_TIMEOUT",
                        "Request processing timed out.",
                    )
                await self._respond(response)
                error = response.get("error")
                error_code = error.get("code") if isinstance(error, dict) else None
                logged_tag = tag if tag in {"internship", "training"} else "unknown"
                self._logger.info(
                    "TCP request tag=%s batch_size=%s success=%s error_code=%s duration_ms=%.3f",
                    logged_tag,
                    batch_size,
                    response.get("success") is True,
                    error_code,
                    (monotonic() - started) * 1000,
                )
            except ProtocolError as error:
                self._logger.warning("TCP protocol failure error_code=%s", error.code)
                try:
                    await self._respond(error_response(tag, error.code, error.message))
                except (ConnectionError, FrameError, OSError, ProtocolError):
                    return
            except FrameError:
                return
            except (ConnectionError, OSError):
                return
