from functools import partial
from importlib import import_module
from pathlib import Path
import signal
import sys
import threading
import time

# Make service modules and shared utilities available when run directly.
SERVICE_DIR = Path(__file__).resolve().parent.parent
SHARED_DIR = SERVICE_DIR.parent / "shared"
for module_dir in (
    SERVICE_DIR / "event-listener",
    SERVICE_DIR / "resume-pipeline" / "resume-parser",
    SERVICE_DIR / "resume-pipeline",
    SERVICE_DIR / "int-res-shared",
    SERVICE_DIR.parent,
    SHARED_DIR,
    SERVICE_DIR / "event-managers" / "router",
    SERVICE_DIR / "event-managers" / "handler",
):
    sys.path.insert(0, str(module_dir))

from internships.src import config
from shared.logs.log_config import get_logger


def main() -> None:
    # Load local configuration before any loggers or server modules are created.
    config.load_environment()
    config.configure_ml_environment()

    # Configure logging on the main thread before importing server modules.
    try:
        logger = get_logger("main")
    except OSError:
        print("ERROR: Cannot open LOG_FILE", file=sys.stderr)
        sys.exit(2)

    # Import application modules only after logging is configured.
    event_queue = import_module("event_queue")
    intake_handler = import_module("intake-handler")
    resume_handler = import_module("resume-handler")
    internship_handler = import_module("internship-handler")
    writer_handler = import_module("writer-handler")
    db_runtime_module = import_module("shared.db-utils.runtime")
    event_router = import_module("event_router")
    tcp_listener = import_module("tcp_listener")

    try:
        settings = config.load_settings()
    except ValueError as error:
        logger.error("%s", error)
        sys.exit(2)

    host = settings.host
    port = settings.port
    max_size = settings.queue_max_size
    shutdown_timeout = settings.shutdown_timeout
    # Initialize event queue, handler registry, and event router
    intake_queue = event_queue.create_queue(max_size)
    resume_queue = event_queue.create_queue(max_size)
    internship_queue = event_queue.create_queue(max_size)
    writer_queue = event_queue.create_queue(max_size)

    registry = event_queue.HandlerRegistry()
    router = event_router.EventRouter()
    writer_registry = event_queue.HandlerRegistry()
    writer_router = event_router.EventRouter()
    db_runtime = db_runtime_module.DatabaseRuntime()

    # Register supported event types
    intake_handler.register_handlers(router, resume_queue=resume_queue, internship_queue=internship_queue)
    internship_handler.register_handlers(
        router, internship_queue=internship_queue,
        writer_queue=writer_queue,
        esco_csv=settings.esco_csv, esco_cache_dir=settings.esco_cache_dir,
    )
    resume_handler.register_handlers(router, resume_queue=resume_queue, writer_queue=writer_queue, esco_csv=settings.esco_csv, esco_cache_dir=settings.esco_cache_dir)
    router.register("SEND_TO_MATCH_ENGINE", partial(event_queue.enqueue, writer_queue))
    writer_handler.register_handlers(
        writer_router, db_runtime=db_runtime, match_host=settings.match_host, match_port=settings.match_port,
    )

    # Register the router with the event queue worker
    registry.register(partial(intake_handler.process_event, router=router))
    writer_registry.register(writer_router.route)

    class WriterWorker(event_queue.Worker):
        def _run(self):
            try:
                db_runtime.start()
                super()._run()
            finally:
                try:
                    db_runtime.close()
                except Exception as error:
                    logger.warning("Database runtime cleanup failed: exception_type=%s", type(error).__name__)

    intake_worker = event_queue.Worker(intake_queue, registry)
    resume_worker = event_queue.Worker(resume_queue, registry)
    internship_worker = event_queue.Worker(internship_queue, registry)
    writer_worker = WriterWorker(writer_queue, writer_registry)

    server = None
    stopping = threading.Event()

    def request_shutdown(signum=None, frame=None):
        if not stopping.is_set():
            logger.info("Shutdown requested")
            stopping.set()
            if server is not None:
                threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    intake_worker.start()
    resume_worker.start()
    internship_worker.start()
    writer_worker.start()

    try:
        for attempt in range(1, config.BIND_ATTEMPTS + 1):
            if stopping.is_set():
                return
            try:
                server = tcp_listener.create_server(host, port, intake_queue)
                break
            except OSError:
                logger.warning(
                    "Bind failed: host=%s port=%s attempt=%s/%s",
                    host, port, attempt, config.BIND_ATTEMPTS,
                )
                if attempt == config.BIND_ATTEMPTS:
                    logger.error("Unable to bind server after %s attempts", config.BIND_ATTEMPTS)
                    sys.exit(1)
                if stopping.wait(config.BIND_RETRY_DELAY_SECONDS):
                    return

        if not stopping.is_set():
            logger.info(
                "Server started: host=%s port=%s queue_max_size=%s",
                host, port, max_size,
            )
            server.serve_forever()
    except KeyboardInterrupt:
        request_shutdown()
    finally:
        deadline = time.monotonic() + shutdown_timeout

        def remaining_time():
            return max(0, deadline - time.monotonic())

        try:
            clients_alive = tcp_listener.close_clients(server, remaining_time()) if server else 0
            undelivered = event_queue.drain(intake_queue, remaining_time())
            undelivered += event_queue.drain(resume_queue, remaining_time())
            undelivered += event_queue.drain(internship_queue, remaining_time())
            undelivered += event_queue.drain(writer_queue, remaining_time())
            logger.info("drain completed: remaining=%s", undelivered)
            workers_alive = event_queue.stop_workers(intake_queue, [intake_worker], remaining_time(), "intake queue")
            workers_alive += event_queue.stop_workers(resume_queue, [resume_worker], remaining_time(), "resume queue")
            workers_alive += event_queue.stop_workers(
                internship_queue, [internship_worker], remaining_time(), "internship queue",
            )
            workers_alive += event_queue.stop_workers(
                writer_queue, [writer_worker], remaining_time(), "writer queue",
            )
            if undelivered or workers_alive or clients_alive:
                logger.warning(
                    "Shutdown timed out: undelivered=%s workers_alive=%s clients_alive=%s",
                    undelivered, workers_alive, clients_alive,
                )
        finally:
            if server is not None:
                server.server_close()


if __name__ == "__main__":
    main()
