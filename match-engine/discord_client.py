# Sends match results from the match engine to the Discord bot over TCP (the engine is the client here).
import json
import os
import socket

from shared.logs.log_config import get_logger


log = get_logger("discord_client")

HOST = os.environ.get("DISCORD_HOST", "127.0.0.1")
PORT = int(os.environ.get("DISCORD_PORT", "9001"))
TIMEOUT_SECONDS = 5


def send_match(match):
    """Send one match as one JSON line. Returns True if sent.
    Never raises: a bot that is down must not crash the engine's worker."""
    try:
        line = json.dumps(match) + "\n"                    # json.dumps escapes newlines inside text
        with socket.create_connection((HOST, PORT), timeout=TIMEOUT_SECONDS) as s:
            s.sendall(line.encode("utf-8"))
        return True
    except OSError as err:
        log.warning("could not reach Discord bot at %s:%s (%s)", HOST, PORT, type(err).__name__)
        return False
