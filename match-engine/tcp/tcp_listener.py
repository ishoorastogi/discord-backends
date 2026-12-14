import json
import math
import os
import socketserver
from queue import Full, Queue
from typing import TypedDict

from shared.logs.log_config import get_logger


MAX_MESSAGE_BYTES = 1024 * 1024
logger = get_logger("TCP-Match")


class InternshipVector(TypedDict):
    internship_id: str
    vector: list[float]


def parse_vector(line: bytes) -> InternshipVector:
    payload = json.loads(line.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")

    internship_id = payload.get("internship_id")
    if not isinstance(internship_id, str) or not internship_id.strip():
        raise ValueError("expected a nonempty internship_id")

    vector = payload.get("vector")
    if not isinstance(vector, list) or not vector:
        raise ValueError("expected a nonempty vector")

    values = []
    for value in vector:
        if type(value) not in (int, float):
            raise ValueError("expected numeric vector values")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("expected finite vector values")
        values.append(number)

    return {"internship_id": internship_id, "vector": values}


class VectorRequestHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        while line := self.rfile.readline(MAX_MESSAGE_BYTES + 2):
            complete = line.endswith(b"\n")
            if len(line) - int(complete) > MAX_MESSAGE_BYTES:
                logger.warning("Closing connection after oversized message")
                return
            if not complete:
                logger.warning("Discarding incomplete message")
                return

            try:
                event = parse_vector(line)
            except (ValueError, OverflowError, RecursionError):
                logger.warning("Discarding invalid internship vector message")
                continue

            try:
                self.server.vector_queue.put_nowait(event)
            except Full:
                logger.warning("Discarding internship vector because the queue is full")


class VectorTCPServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def __init__(self, address: tuple[str, int], vector_queue: Queue[InternshipVector]):
        self.vector_queue = vector_queue
        super().__init__(address, VectorRequestHandler)
