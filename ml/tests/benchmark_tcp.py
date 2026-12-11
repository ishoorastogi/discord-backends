"""Lightweight operational benchmark; this is not a model evaluation."""

import asyncio
import json
from resource import RUSAGE_SELF, getrusage
import sys
from time import perf_counter
from unittest.mock import Mock

from ml.classification.contracts import InternshipRecord
from ml.config.settings import ServiceConfig
from ml.main import create_classification_service, create_router
from ml.tcp.framing import frame_payload, read_frame
from ml.tcp.protocol import decode_message, encode_message
from ml.tcp.server import TCPServer


def _record(index: int) -> dict:
    return {
        "id": str(index),
        "company": "Benchmark",
        "role": "Software Engineering Intern",
        "location": "Local",
        "locations": ["Local"],
        "applicationUrl": "https://example.invalid/benchmark",
        "datePosted": 0,
    }


async def _roundtrip(reader, writer, records) -> float:
    request = {"tag": "internship", "data": records}
    started = perf_counter()
    writer.write(frame_payload(encode_message(request), max_size=16 * 1024 * 1024))
    await writer.drain()
    response = decode_message(
        await read_frame(reader, max_size=16 * 1024 * 1024, timeout=120)
    )
    if not response.get("success") or len(response["data"]) != len(records):
        raise RuntimeError("benchmark request failed")
    return perf_counter() - started


async def benchmark() -> dict:
    config = ServiceConfig(port=0, read_timeout=120, request_timeout=120)
    startup_started = perf_counter()
    service = create_classification_service(config)
    router, executor = create_router(service, config)
    server = TCPServer(router, config, Mock())
    await server.start()
    startup_seconds = perf_counter() - startup_started
    direct: dict[int, float] = {}
    tcp: dict[int, float] = {}
    try:
        reader, writer = await asyncio.open_connection(*server.address)
        for size in (1, 10, 100, 1_000, 10_000):
            records = [_record(index) for index in range(size)]
            contracts = tuple(InternshipRecord(**record) for record in records)
            started = perf_counter()
            service.classify_batch(contracts)
            direct[size] = perf_counter() - started
            tcp[size] = await _roundtrip(reader, writer, records)
        writer.close()
        await writer.wait_closed()

        async def concurrent_client(offset: int) -> float:
            reader, writer = await asyncio.open_connection(*server.address)
            try:
                return await _roundtrip(
                    reader,
                    writer,
                    [_record(offset + index) for index in range(100)],
                )
            finally:
                writer.close()
                await writer.wait_closed()

        concurrent_started = perf_counter()
        concurrent_latencies = await asyncio.gather(
            *(concurrent_client(client * 100) for client in range(4))
        )
        concurrent_elapsed = perf_counter() - concurrent_started
    finally:
        await server.stop()
        await executor.close(config.shutdown_timeout)
    maximum_rss = getrusage(RUSAGE_SELF).ru_maxrss
    rss_bytes = maximum_rss if sys.platform == "darwin" else maximum_rss * 1024
    return {
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
        },
        "startup_ms": startup_seconds * 1000,
        "direct_ms": {str(size): duration * 1000 for size, duration in direct.items()},
        "tcp_ms": {str(size): duration * 1000 for size, duration in tcp.items()},
        "concurrent_4x100_ms": concurrent_elapsed * 1000,
        "concurrent_client_ms": [duration * 1000 for duration in concurrent_latencies],
        "concurrent_records_per_second": 400 / concurrent_elapsed,
        "peak_rss_bytes": rss_bytes,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(benchmark()), indent=2, sort_keys=True))
