import asyncio
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from ml.classification.contracts import InternshipRecord
from ml.config.settings import ServiceConfig
from ml.main import create_classification_service, create_router
from ml.learning.config import LearningConfig
from ml.learning.service import LearningService
from ml.tcp.framing import frame_payload, read_frame
from ml.tcp.protocol import decode_message, encode_message
from ml.tcp.server import TCPServer


def _internship(identifier="1", role="Software Engineering Intern"):
    return {
        "id": identifier,
        "company": "Example Company",
        "role": role,
        "location": "Dallas, TX",
        "locations": ["Dallas, TX"],
        "applicationUrl": "https://example.invalid/job",
        "datePosted": 1,
    }


class _Router:
    def __init__(self, *, delay=0.0, response_size=0):
        self.delay = delay
        self.response_size = response_size

    async def route(self, request, /):
        if self.delay:
            await asyncio.sleep(self.delay)
        return {
            "tag": request.get("tag") if isinstance(request, dict) else None,
            "success": True,
            "data": "x" * self.response_size if self.response_size else request,
        }


class TCPServerTests(unittest.IsolatedAsyncioTestCase):
    def config(self, **changes):
        values = {
            "port": 0,
            "read_timeout": 0.3,
            "write_timeout": 0.3,
            "request_timeout": 0.3,
            "shutdown_timeout": 1.0,
            "max_request_size": 4096,
            "max_response_size": 4096,
        }
        values.update(changes)
        return ServiceConfig(**values)

    async def start(self, router=None, **config):
        server = TCPServer(router or _Router(), self.config(**config), Mock())
        await server.start()
        self.addAsyncCleanup(server.stop)
        return server

    async def connect(self, server):
        return await asyncio.open_connection(*server.address)

    async def request(self, reader, writer, message):
        writer.write(frame_payload(encode_message(message), max_size=16 * 1024 * 1024))
        await writer.drain()
        return decode_message(await read_frame(reader, max_size=16 * 1024 * 1024, timeout=1))

    async def close_client(self, writer):
        writer.close()
        await writer.wait_closed()

    async def test_persistent_connection_and_multiple_buffered_messages(self):
        server = await self.start()
        reader, writer = await self.connect(server)
        first = {"tag": "one", "data": 1}
        second = {"tag": "two", "data": 2}
        writer.write(
            frame_payload(encode_message(first), max_size=4096)
            + frame_payload(encode_message(second), max_size=4096)
        )
        await writer.drain()
        responses = [
            decode_message(await read_frame(reader, max_size=4096, timeout=1)),
            decode_message(await read_frame(reader, max_size=4096, timeout=1)),
        ]
        self.assertEqual([response["data"] for response in responses], [first, second])
        await self.close_client(writer)

    async def test_idle_persistent_connection_does_not_expire(self):
        server = await self.start(read_timeout=0.03)
        reader, writer = await self.connect(server)
        await asyncio.sleep(0.1)
        response = await self.request(reader, writer, {"tag": "after-idle", "data": 1})
        self.assertTrue(response["success"])
        await asyncio.sleep(0.1)
        response = await self.request(reader, writer, {"tag": "after-idle-again", "data": 2})
        self.assertEqual(response["data"]["data"], 2)
        await self.close_client(writer)

    async def test_fragmented_message(self):
        server = await self.start()
        reader, writer = await self.connect(server)
        message = {"tag": "fragmented", "data": []}
        framed = frame_payload(encode_message(message), max_size=4096)
        for byte in framed:
            writer.write(bytes((byte,)))
            await writer.drain()
        response = decode_message(await read_frame(reader, max_size=4096, timeout=1))
        self.assertEqual(response["data"], message)
        await self.close_client(writer)

    async def test_invalid_encoding_and_json_recover_on_same_connection(self):
        server = await self.start()
        reader, writer = await self.connect(server)
        for payload, code in ((b"\xff", "INVALID_ENCODING"), (b"{bad", "INVALID_JSON")):
            writer.write(frame_payload(payload, max_size=4096))
            await writer.drain()
            response = decode_message(await read_frame(reader, max_size=4096, timeout=1))
            self.assertEqual(response["error"]["code"], code)
        valid = await self.request(reader, writer, {"tag": "valid", "data": []})
        self.assertTrue(valid["success"])
        await self.close_client(writer)

    async def test_oversized_request_returns_error_and_closes_connection(self):
        server = await self.start(max_request_size=32)
        reader, writer = await self.connect(server)
        writer.write(struct.pack(">I", 33))
        await writer.drain()
        response = decode_message(await read_frame(reader, max_size=4096, timeout=1))
        self.assertEqual(response["error"]["code"], "OVERSIZED_MESSAGE")
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
        await self.close_client(writer)

    async def test_oversized_response_is_structured_and_closes_connection(self):
        server = await self.start(_Router(response_size=1000), max_response_size=256)
        reader, writer = await self.connect(server)
        response = await self.request(reader, writer, {"tag": "large", "data": []})
        self.assertEqual(response["error"]["code"], "OVERSIZED_RESPONSE")
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
        await self.close_client(writer)

    async def test_read_and_processing_timeouts(self):
        server = await self.start(read_timeout=0.03)
        reader, writer = await self.connect(server)
        writer.write(b"\x00")
        await writer.drain()
        response = decode_message(await read_frame(reader, max_size=4096, timeout=1))
        self.assertEqual(response["error"]["code"], "REQUEST_TIMEOUT")
        await self.close_client(writer)

        slow = await self.start(_Router(delay=0.1), request_timeout=0.02)
        reader, writer = await self.connect(slow)
        response = await self.request(reader, writer, {"tag": "slow", "data": []})
        self.assertEqual(response["error"]["code"], "REQUEST_TIMEOUT")
        await self.close_client(writer)

    async def test_connection_limit_and_recovery(self):
        server = await self.start(max_connections=1)
        first_reader, first_writer = await self.connect(server)
        await asyncio.sleep(0.02)
        second_reader, second_writer = await self.connect(server)
        capacity = decode_message(
            await read_frame(second_reader, max_size=4096, timeout=1)
        )
        self.assertEqual(capacity["error"]["code"], "SERVER_CAPACITY")
        await self.close_client(second_writer)
        await self.close_client(first_writer)
        await asyncio.sleep(0.02)
        reader, writer = await self.connect(server)
        response = await self.request(reader, writer, {"tag": "recovered", "data": []})
        self.assertTrue(response["success"])
        await self.close_client(writer)

    async def test_multiple_concurrent_clients_and_disconnects(self):
        server = await self.start(max_connections=8)

        async def one(index):
            reader, writer = await self.connect(server)
            response = await self.request(reader, writer, {"tag": "client", "data": index})
            await self.close_client(writer)
            return response["data"]["data"]

        self.assertEqual(await asyncio.gather(*(one(index) for index in range(8))), list(range(8)))
        _reader, writer = await self.connect(server)
        writer.write(struct.pack(">I", 20) + b"partial")
        await writer.drain()
        await self.close_client(writer)

    async def test_graceful_shutdown_closes_clients(self):
        server = await self.start()
        reader, writer = await self.connect(server)
        await asyncio.sleep(0.01)
        await server.stop()
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
        await self.close_client(writer)


class ProductionTCPIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_classifier_end_to_end_and_direct_equivalence(self):
        config = ServiceConfig(
            port=0,
            read_timeout=1,
            write_timeout=1,
            request_timeout=10,
            shutdown_timeout=2,
        )
        service = create_classification_service(config)
        router, executor = create_router(service, config)
        server = TCPServer(router, config, Mock())
        await server.start()
        try:
            reader, writer = await asyncio.open_connection(*server.address)
            records = [
                _internship("2", "Software Engineering Intern"),
                _internship("1", "!!!"),
                _internship("2", "Machine Learning and Data Science Intern"),
            ]
            request = {"tag": "internship", "data": records}
            writer.write(frame_payload(encode_message(request), max_size=config.max_request_size))
            await writer.drain()
            response = decode_message(
                await read_frame(reader, max_size=config.max_response_size, timeout=2)
            )
            direct = service.classify_batch(
                tuple(InternshipRecord(**record) for record in records)
            )
            expected = []
            for result in direct:
                prediction = result.prediction
                item = {
                    "id": result.id,
                    "status": prediction.status.value,
                    "categories": list(prediction.selected_categories),
                    "modelVersion": result.model_version,
                }
                if prediction.zero_feature_abstention:
                    item["learningMetadata"] = {"zeroFeatureAbstention": True}
                else:
                    item["probabilities"] = dict(zip(prediction.categories, prediction.scores, strict=True))
                    item["uncertainty"] = dict(zip(prediction.categories, prediction.uncertainties, strict=True))
                    item["overallUncertainty"] = prediction.overall_uncertainty
                expected.append(item)
            self.assertEqual(response, {"tag": "internship", "success": True, "data": expected})

            for tag, code in (("training", "NOT_IMPLEMENTED"), ("unknown", "UNKNOWN_TAG")):
                writer.write(
                    frame_payload(
                        encode_message({"tag": tag, "data": []}),
                        max_size=config.max_request_size,
                    )
                )
                await writer.drain()
                result = decode_message(
                    await read_frame(reader, max_size=config.max_response_size, timeout=2)
                )
                self.assertEqual(result["error"]["code"], code)
            writer.close()
            await writer.wait_closed()
        finally:
            await server.stop()
            self.assertEqual(await executor.close(2), 0)

    async def test_learning_operations_use_existing_persistent_tcp_protocol(self):
        config = ServiceConfig(port=0, read_timeout=1, write_timeout=1, request_timeout=10, shutdown_timeout=2)
        service = create_classification_service(config)
        source = Path(__file__).parents[1] / "learning" / "data"
        with TemporaryDirectory(dir=Path(__file__).parent) as directory:
            learning = LearningService(LearningConfig(
                state_directory=Path(directory), source_data_directory=source,
                management_token="secret",
            ))
            router, executor = create_router(service, config, learning=learning)
            server = TCPServer(router, config, Mock())
            await server.start()
            try:
                reader, writer = await asyncio.open_connection(*server.address)
                for request, expected in (
                    ({"tag": "learning_status", "data": {}}, False),
                    ({"tag": "learning_enable", "data": {"authorization": "secret"}}, True),
                    ({"tag": "learning_status", "data": {}}, True),
                ):
                    writer.write(frame_payload(encode_message(request), max_size=config.max_request_size))
                    await writer.drain()
                    response = decode_message(await read_frame(reader, max_size=config.max_response_size, timeout=2))
                    self.assertTrue(response["success"])
                    self.assertEqual(response["data"]["enabled"], expected)
                writer.close(); await writer.wait_closed()
            finally:
                await server.stop()
                self.assertEqual(await executor.close(2), 0)


if __name__ == "__main__":
    unittest.main()
