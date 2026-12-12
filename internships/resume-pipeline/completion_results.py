"""Process-local result queue helper.

Internship consumers call get_result_queue() in the backend process and drain
INTERNSHIP_COMPLETED events with get() and task_done(). Results are not durable.
The bounded queue can fill if no consumer drains it. Resumes use RESUME_WRITE.
"""
from threading import Lock

from shared.event_queue import create_queue

_result_queue = None
_lock = Lock()


def get_result_queue(max_size=1000):
    """Return the shared result queue; initialize once with a positive bound."""
    global _result_queue
    with _lock:
        if _result_queue is None:
            _result_queue = create_queue(max_size)
        return _result_queue
