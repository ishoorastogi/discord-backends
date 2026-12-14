import unittest
from queue import Queue
from threading import Event
from unittest.mock import patch

import main


class MatchingWorkerTest(unittest.TestCase):
    def test_worker_consumes_internships_from_main_queue(self) -> None:
        internship = {"internship_id": "intern-123", "vector": [0.1, 0.2]}
        internship_queue = Queue()
        internship_queue.put(internship)
        stop_event = Event()
        stop_event.set()

        with patch.object(main, "process_internship") as process_internship:
            main.run_matching_worker(internship_queue, stop_event)

        process_internship.assert_called_once_with(internship)
        self.assertEqual(internship_queue.unfinished_tasks, 0)

    def test_server_port_is_8008(self) -> None:
        self.assertEqual(main.PORT, 8008)


if __name__ == "__main__":
    unittest.main()
