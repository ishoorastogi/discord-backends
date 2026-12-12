"""Exercise the match-engine listener with a client on a real local socket."""

import json
import socket
import unittest
from queue import Queue
from threading import Thread

from .tcp_listener import VectorTCPServer


class FakeTCPClientTest(unittest.TestCase):
    def test_server_skips_invalid_message_and_queues_valid_vectors_in_order(self) -> None:
        vectors = Queue()
        first = {"internship_id": "demo-123", "vector": [0.12, -0.37, 0.88]}
        second = {"internship_id": "demo-456", "vector": [0.25, 0.5, -0.75]}
        messages = f"not-json\n{json.dumps(first)}\n{json.dumps(second)}\n"

        with VectorTCPServer(("127.0.0.1", 0), vectors) as server:
            listener = Thread(target=server.serve_forever)
            listener.start()
            try:
                with socket.create_connection(server.server_address, timeout=2) as client:
                    client.sendall(messages.encode("utf-8"))

                self.assertEqual(vectors.get(timeout=2), first)
                self.assertEqual(vectors.get(timeout=2), second)
            finally:
                server.shutdown()
                listener.join()
