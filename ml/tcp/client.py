"""Development-only client for manually exercising the local ML TCP service."""

import argparse
import json
import socket
import struct


def _request(tag: str, role: str) -> dict:
    if tag == "training":
        return {"tag": "training", "data": []}
    return {
        "tag": "internship",
        "data": [
            {
                "id": "manual-test",
                "company": "Example Company",
                "role": role,
                "location": "Dallas, TX",
                "locations": ["Dallas, TX"],
                "applicationUrl": "https://example.invalid/jobs/manual-test",
                "datePosted": 0,
            }
        ],
    }


def send_request(host: str, port: int, request: dict, timeout: float = 10.0) -> dict:
    payload = json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8")
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.sendall(struct.pack(">I", len(payload)) + payload)
        header = _receive_exactly(connection, 4)
        (length,) = struct.unpack(">I", header)
        response = _receive_exactly(connection, length)
    return json.loads(response.decode("utf-8"))


def _receive_exactly(connection: socket.socket, size: int) -> bytes:
    received = bytearray()
    while len(received) < size:
        chunk = connection.recv(size - len(received))
        if not chunk:
            raise ConnectionError("server closed before returning a complete frame")
        received.extend(chunk)
    return bytes(received)


def main() -> int:
    parser = argparse.ArgumentParser(description="Send one request to the local ML service")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tag", choices=("internship", "training"), default="internship")
    parser.add_argument("--role", default="Software Engineering Intern")
    arguments = parser.parse_args()
    print(
        json.dumps(
            send_request(
                arguments.host,
                arguments.port,
                _request(arguments.tag, arguments.role),
            ),
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
