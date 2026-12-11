import asyncio
import threading
import time
import unittest

from ml.classification.results.contracts import ClassificationResult, ModelPrediction
from ml.routing.execution import InferenceExecutor
from ml.routing.handlers.internship import InternshipHandler
from ml.routing.handlers.training import TrainingHandler
from ml.routing.router import Router


def _prediction(status: str) -> ModelPrediction:
    categories = ("software_engineering", "computer_engineering")
    if status == "classified":
        return ModelPrediction(categories, (0.9, 0.1), (0.5, 0.5), (True, False))
    if status == "no_categories":
        return ModelPrediction(categories, (0.1, 0.1), (0.5, 0.5), (False, False))
    return ModelPrediction(
        categories,
        (0.0, 0.0),
        (0.5, 0.5),
        (False, False),
        zero_feature_abstention=True,
    )


class _Service:
    def __init__(self):
        self.calls = []

    def classify_batch(self, records, /):
        self.calls.append(records)
        return tuple(
            ClassificationResult(record.id, _prediction(record.role)) for record in records
        )

    def classify_one(self, record, /):
        return self.classify_batch((record,))[0]


def _record(identifier="1", role="classified", **changes):
    value = {
        "id": identifier,
        "company": "Example",
        "role": role,
        "location": "Dallas, TX",
        "locations": ["Dallas, TX"],
        "applicationUrl": "https://example.invalid/job",
        "datePosted": 1,
    }
    value.update(changes)
    return value


class _SyntheticHandler:
    async def handle(self, data, /):
        return {"tag": "synthetic", "success": True, "data": data}


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.executor = InferenceExecutor(1)
        self.service = _Service()
        self.handler = InternshipHandler(self.service, self.executor, max_batch_size=10_000)
        self.router = Router(
            {"internship": self.handler, "training": TrainingHandler()}
        )

    async def asyncTearDown(self):
        await self.executor.close(1)

    async def test_dispatches_registered_handlers_and_training_placeholder(self):
        internship = await self.router.route(
            {"tag": "internship", "data": [_record()]}
        )
        self.assertTrue(internship["success"])
        training = await self.router.route({"tag": "training", "data": []})
        self.assertEqual(training["error"]["code"], "NOT_IMPLEMENTED")

    async def test_unknown_tag_and_invalid_envelopes(self):
        unknown = await self.router.route({"tag": "other", "data": []})
        self.assertEqual(unknown["error"]["code"], "UNKNOWN_TAG")
        for invalid in (None, [], {}, {"tag": "internship"}, {"tag": 1, "data": []},
                        {"tag": "internship", "data": [], "extra": 1}):
            with self.subTest(invalid=invalid):
                response = await self.router.route(invalid)
                self.assertEqual(response["error"]["code"], "INVALID_REQUEST")

    async def test_synthetic_handler_requires_no_server_change(self):
        router = Router({"synthetic": _SyntheticHandler()})
        response = await router.route({"tag": "synthetic", "data": {"value": 1}})
        self.assertEqual(response["data"], {"value": 1})

    async def test_preserves_ids_order_duplicates_and_all_statuses(self):
        response = await self.router.route(
            {
                "tag": "internship",
                "data": [
                    _record("same", "classified"),
                    _record("same", "no_categories", company="Changed"),
                    _record("last", "zero_feature_abstention"),
                ],
            }
        )
        self.assertEqual([item["id"] for item in response["data"]], ["same", "same", "last"])
        self.assertEqual(
            [item["status"] for item in response["data"]],
            ["classified", "no_categories", "zero_feature_abstention"],
        )
        self.assertEqual(response["data"][0]["categories"], ["software_engineering"])

    async def test_empty_and_large_batches(self):
        empty = await self.router.route({"tag": "internship", "data": []})
        self.assertEqual(empty["data"], [])
        records = [_record(str(index)) for index in range(10_000)]
        large = await self.router.route({"tag": "internship", "data": records})
        self.assertEqual(len(large["data"]), 10_000)

    async def test_invalid_batch_is_atomic_and_reports_index(self):
        response = await self.router.route(
            {"tag": "internship", "data": [_record(), {"id": "bad"}]}
        )
        self.assertEqual(response["error"]["code"], "INVALID_INTERNSHIP")
        self.assertEqual(response["error"]["recordIndex"], 1)
        self.assertEqual(self.service.calls, [])

    async def test_oversized_batch(self):
        handler = InternshipHandler(self.service, self.executor, max_batch_size=1)
        response = await Router({"internship": handler}).route(
            {"tag": "internship", "data": [_record("1"), _record("2")]}
        )
        self.assertEqual(response["error"]["code"], "OVERSIZED_BATCH")

    async def test_non_role_fields_do_not_change_handler_input_role(self):
        await self.router.route(
            {
                "tag": "internship",
                "data": [
                    _record("1", "classified", company="A"),
                    _record("2", "classified", company="B", location="Elsewhere"),
                ],
            }
        )
        records = self.service.calls[-1]
        self.assertEqual(tuple(record.role for record in records), ("classified", "classified"))


class ExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_execution(self):
        executor = InferenceExecutor(1)
        lock = threading.Lock()
        active = 0
        maximum = 0

        def operation():
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            time.sleep(0.03)
            with lock:
                active -= 1

        await asyncio.gather(executor.run(operation), executor.run(operation))
        self.assertEqual(maximum, 1)
        self.assertEqual(await executor.close(1), 0)

    async def test_cancelled_request_retains_capacity_until_worker_finishes(self):
        executor = InferenceExecutor(1)
        started = threading.Event()
        release = threading.Event()
        second_started = threading.Event()

        def first():
            started.set()
            release.wait(1)

        first_task = asyncio.create_task(executor.run(first))
        await asyncio.to_thread(started.wait, 1)
        first_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first_task
        second_task = asyncio.create_task(executor.run(second_started.set))
        await asyncio.sleep(0.03)
        self.assertFalse(second_started.is_set())
        release.set()
        await asyncio.wait_for(second_task, 1)
        self.assertEqual(await executor.close(1), 0)


if __name__ == "__main__":
    unittest.main()
