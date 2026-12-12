import json
import socket
import unittest
from queue import Queue
from threading import Thread

from .tcp_listener import VectorTCPServer


class VectorTCPServerTest(unittest.TestCase):
    def test_received_vector_is_added_to_shared_queue(self) -> None:
        vector_queue = Queue()
        event = {"internship_id": "intern-123", "vector": [0.12, -0.37, 0.88]}
        message = (json.dumps(event) + "\n").encode("utf-8")

        with VectorTCPServer(("127.0.0.1", 0), vector_queue) as server:
            listener = Thread(target=server.serve_forever)
            listener.start()
            try:
                with socket.create_connection(server.server_address, timeout=2) as client:
                    client.sendall(message)
                    self.assertEqual(vector_queue.get(timeout=2), event)
            finally:
                server.shutdown()
                listener.join()


if __name__ == "__main__":
    unittest.main()
