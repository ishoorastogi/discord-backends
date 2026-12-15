import asyncio
import struct


HEADER_SIZE = 4


class ConnectionClosed(EOFError):
    pass


class FrameError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def frame_payload(payload: bytes, *, max_size: int) -> bytes:
    if not payload:
        raise FrameError("INVALID_FRAMING", "Payload length must be positive.")
    if len(payload) > max_size:
        raise FrameError("OVERSIZED_MESSAGE", "Message exceeds the configured size limit.")
    return struct.pack(">I", len(payload)) + payload


async def _read_exactly(
    reader: asyncio.StreamReader,
    size: int,
    timeout: float | None,
    *,
    clean_close: bool = False,
) -> bytes:
    try:
        return await asyncio.wait_for(reader.readexactly(size), timeout=timeout)
    except TimeoutError as error:
        raise FrameError("REQUEST_TIMEOUT", "Timed out while reading request.") from error
    except asyncio.IncompleteReadError as error:
        if not error.partial and (size == HEADER_SIZE or clean_close):
            raise ConnectionClosed from error
        raise FrameError("INVALID_FRAMING", "Connection ended during a framed message.") from error


async def read_frame(
    reader: asyncio.StreamReader,
    *,
    max_size: int,
    timeout: float,
    allow_idle: bool = False,
) -> bytes:
    if allow_idle:
        first_byte = await _read_exactly(reader, 1, None, clean_close=True)
        header = first_byte + await _read_exactly(reader, HEADER_SIZE - 1, timeout)
    else:
        header = await _read_exactly(reader, HEADER_SIZE, timeout)
    (length,) = struct.unpack(">I", header)
    if length == 0:
        raise FrameError("INVALID_FRAMING", "Payload length must be positive.")
    if length > max_size:
        raise FrameError("OVERSIZED_MESSAGE", "Message exceeds the configured size limit.")
    return await _read_exactly(reader, length, timeout)


async def write_frame(
    writer: asyncio.StreamWriter,
    payload: bytes,
    *,
    max_size: int,
    timeout: float,
) -> None:
    framed = frame_payload(payload, max_size=max_size)
    writer.write(framed)
    try:
        await asyncio.wait_for(writer.drain(), timeout=timeout)
    except TimeoutError as error:
        raise FrameError("REQUEST_TIMEOUT", "Timed out while writing response.") from error
