import os
import sys
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.logs.log_config import get_logger
from tcp.tcp_listener import InternshipVector, VectorTCPServer


HOST = os.environ.get("TCP_HOST", "127.0.0.1")
PORT = 8008
logger = get_logger("match-engine")


def process_internship(internship: InternshipVector) -> None:
    """Stage an internship for matching once resume integration is available."""
    logger.info(
        "Internship ready for matching: internship_id=%s dimensions=%d",
        internship["internship_id"],
        len(internship["vector"]),
    )
    # Resume retrieval and comparison will be connected here in a future change.


def run_matching_worker(
    internship_queue: Queue[InternshipVector],
    stop_event: Event,
) -> None:
    """Consume received internships for the matching component."""
    while not stop_event.is_set() or not internship_queue.empty():
        try:
            internship = internship_queue.get(timeout=0.1)
        except Empty:
            continue

        try:
            process_internship(internship)
        except Exception as error:
            logger.error(
                "Matching failed: internship_id=%s error=%s",
                internship["internship_id"],
                type(error).__name__,
            )
        finally:
            internship_queue.task_done()


def main() -> int:
    try:
        queue_size = int(os.environ.get("QUEUE_MAX_SIZE", "1000"))
        if queue_size < 1:
            raise ValueError
    except ValueError:
        logger.error("QUEUE_MAX_SIZE must be positive")
        return 2

    internship_queue: Queue[InternshipVector] = Queue(maxsize=queue_size)
    stop_event = Event()
    matching_worker = Thread(
        target=run_matching_worker,
        args=(internship_queue, stop_event),
        name="internship-matcher",
    )
    matching_worker.start()

    exit_code = 0
    try:
        with VectorTCPServer((HOST, PORT), internship_queue) as server:
            logger.info("Listening for internship vectors on %s:%d", *server.server_address)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        logger.error("TCP server failed: %s", error)
        exit_code = 1
    finally:
        stop_event.set()
        matching_worker.join()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
