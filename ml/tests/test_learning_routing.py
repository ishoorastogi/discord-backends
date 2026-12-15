from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml.learning.config import LearningConfig
from ml.learning.service import LearningService
from ml.routing.handlers.learning import LearningHandler
from ml.routing.router import Router


SOURCE = Path(__file__).parents[1] / "learning" / "data"


class LearningRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = TemporaryDirectory(dir=Path(__file__).parent)
        self.learning = LearningService(LearningConfig(
            state_directory=Path(self.temporary.name), source_data_directory=SOURCE,
            management_token="secret",
        ))
        tags = ("learning_status", "learning_enable", "learning_disable", "learning_events")
        self.router = Router({tag: LearningHandler(tag, self.learning) for tag in tags})

    async def asyncTearDown(self):
        self.temporary.cleanup()

    async def test_status_authorization_enable_disable_and_events(self):
        status = await self.router.route({"tag": "learning_status", "data": {}})
        self.assertFalse(status["data"]["enabled"])
        denied = await self.router.route({"tag": "learning_enable", "data": {"authorization": "wrong"}})
        self.assertEqual(denied["error"]["code"], "UNAUTHORIZED")
        enabled = await self.router.route({"tag": "learning_enable", "data": {"authorization": "secret"}})
        self.assertTrue(enabled["data"]["enabled"])
        events = await self.router.route({"tag": "learning_events", "data": {"after": "0", "limit": 10}})
        self.assertEqual(events["data"]["events"][0]["type"], "learning_enabled")

    async def test_errors_use_existing_envelope(self):
        response = await self.router.route({"tag": "learning_status", "data": []})
        self.assertFalse(response["success"])
        self.assertEqual(response["error"]["code"], "INVALID_LEARNING_REQUEST")


if __name__ == "__main__":
    unittest.main()

