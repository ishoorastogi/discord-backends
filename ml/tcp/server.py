import asyncio
import logging

from ml.config.settings import ServiceConfig
from ml.routing.router import error_response
from ml.tcp.connection import ClientConnection
from ml.tcp.contracts import MessageRouter
from ml.tcp.framing import FrameError, write_frame
from ml.tcp.protocol import encode_message


class TCPServer:
    def __init__(
        self,
        router: MessageRouter,
        config: ServiceConfig,
        logger: logging.Logger,
    ) -> None:
        self._router = router
        self._config = config
        self._logger = logger
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._tasks: set[asyncio.Task] = set()
        self._closing = False
        self._shutdown_requested = asyncio.Event()

    @property
    def address(self) -> tuple[str, int]:
        if self._server is None or not self._server.sockets:
            raise RuntimeError("TCP server is not running")
        host, port = self._server.sockets[0].getsockname()[:2]
        return str(host), int(port)

    async def start(self) -> None:
        if self._server is not None:
            raise RuntimeError("TCP server is already running")
        self._server = await asyncio.start_server(
            self._schedule_client,
            self._config.bind_address,
            self._config.port,
        )
        host, port = self.address
        self._logger.info(
            "ML TCP server started bind_address=%s port=%d max_connections=%d",
            host,
            port,
            self._config.max_connections,
        )

    def _schedule_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _reject_capacity(self, writer: asyncio.StreamWriter) -> None:
        self._logger.warning("TCP connection rejected error_code=SERVER_CAPACITY")
        try:
            await write_frame(
                writer,
                encode_message(
                    error_response(
                        None,
                        "SERVER_CAPACITY",
                        "Server connection capacity has been reached.",
                    )
                ),
                max_size=self._config.max_response_size,
                timeout=self._config.write_timeout,
            )
        except (ConnectionError, FrameError, OSError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self._closing or len(self._writers) >= self._config.max_connections:
            await self._reject_capacity(writer)
            return
        self._writers.add(writer)
        self._logger.info("TCP client connected active_connections=%d", len(self._writers))
        try:
            await ClientConnection(
                reader,
                writer,
                self._router,
                self._config,
                self._logger,
                self._shutdown_requested,
            ).run()
        except Exception as error:
            self._logger.error("TCP connection failed error_type=%s", type(error).__name__)
        finally:
            self._writers.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            self._logger.info("TCP client disconnected active_connections=%d", len(self._writers))

    async def stop(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self._server is not None:
            self._server.close()
        self._shutdown_requested.set()
        if self._server is not None:
            await self._server.wait_closed()
        if self._tasks:
            _done, pending = await asyncio.wait(
                tuple(self._tasks),
                timeout=self._config.shutdown_timeout,
            )
            for task in pending:
                task.cancel()
            for writer in tuple(self._writers):
                writer.close()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        self._logger.info("ML TCP server stopped")
