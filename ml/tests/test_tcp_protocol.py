import asyncio
import struct
import unittest

from ml.tcp.framing import FrameError, frame_payload, read_frame, write_frame
from ml.tcp.protocol import ProtocolError, decode_message, encode_message


class FramingTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_header_and_payload(self):
        payload = b'{"tag":"training","data":[]}'
        frame = frame_payload(payload, max_size=100)
        reader = asyncio.StreamReader()
        pending = asyncio.create_task(read_frame(reader, max_size=100, timeout=1))
        for part in (frame[:1], frame[1:4], frame[4:9], frame[9:]):
            reader.feed_data(part)
            await asyncio.sleep(0)
        self.assertEqual(await pending, payload)

    async def test_multiple_frames_in_one_transmission(self):
        first, second = b"{}", b"[]"
        reader = asyncio.StreamReader()
        reader.feed_data(
            frame_payload(first, max_size=100) + frame_payload(second, max_size=100)
        )
        self.assertEqual(await read_frame(reader, max_size=100, timeout=1), first)
        self.assertEqual(await read_frame(reader, max_size=100, timeout=1), second)

    async def test_invalid_and_oversized_lengths(self):
        for header, code in (
            (struct.pack(">I", 0), "INVALID_FRAMING"),
            (struct.pack(">I", 101), "OVERSIZED_MESSAGE"),
        ):
            with self.subTest(code=code):
                reader = asyncio.StreamReader()
                reader.feed_data(header)
                with self.assertRaises(FrameError) as raised:
                    await read_frame(reader, max_size=100, timeout=1)
                self.assertEqual(raised.exception.code, code)

    async def test_incomplete_payload_and_timeout(self):
        reader = asyncio.StreamReader()
        reader.feed_data(struct.pack(">I", 5) + b"ab")
        reader.feed_eof()
        with self.assertRaises(FrameError) as incomplete:
            await read_frame(reader, max_size=100, timeout=1)
        self.assertEqual(incomplete.exception.code, "INVALID_FRAMING")

        with self.assertRaises(FrameError) as timed_out:
            await read_frame(asyncio.StreamReader(), max_size=100, timeout=0.01)
        self.assertEqual(timed_out.exception.code, "REQUEST_TIMEOUT")

    async def test_write_timeout(self):
        class SlowWriter:
            def write(self, data):
                self.data = data

            async def drain(self):
                await asyncio.sleep(1)

        with self.assertRaises(FrameError) as timed_out:
            await write_frame(SlowWriter(), b"{}", max_size=100, timeout=0.01)
        self.assertEqual(timed_out.exception.code, "REQUEST_TIMEOUT")


class ProtocolTests(unittest.TestCase):
    def test_utf8_json_roundtrip(self):
        message = {"tag": "internship", "data": ["Résumé 中文"]}
        self.assertEqual(decode_message(encode_message(message)), message)

    def test_invalid_utf8_json_and_nonstandard_numbers(self):
        cases = (
            (b"\xff", "INVALID_ENCODING"),
            (b"{bad", "INVALID_JSON"),
            (b'{"number":NaN}', "INVALID_JSON"),
            (b'{"number":Infinity}', "INVALID_JSON"),
            (b'{"number":-Infinity}', "INVALID_JSON"),
        )
        for payload, code in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ProtocolError) as raised:
                    decode_message(payload)
                self.assertEqual(raised.exception.code, code)

    def test_encoder_rejects_nonstandard_numbers(self):
        with self.assertRaises(ProtocolError):
            encode_message({"value": float("nan")})


if __name__ == "__main__":
    unittest.main()
