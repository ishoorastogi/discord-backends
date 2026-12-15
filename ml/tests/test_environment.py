from contextlib import redirect_stdout
from dataclasses import replace
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from ml.config import environment
from ml.config.environment import load_environment
from ml.config.settings import ServiceConfig
from ml.learning.config import LearningConfig
from ml.learning.service import LearningService
from ml.learning.storage import AtomicJSONStore


class EnvironmentLoadingTests(unittest.TestCase):
    def test_loads_standard_dotenv_syntax_from_requested_file(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            path = Path(directory) / ".env"
            path.write_text('export ML_PORT="9123"\nML_BIND_ADDRESS=localhost\n', encoding="utf-8")
            self.assertTrue(load_environment(path))
            self.assertEqual(os.environ["ML_PORT"], "9123")
            self.assertEqual(os.environ["ML_BIND_ADDRESS"], "localhost")

    def test_process_environment_takes_precedence(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(
            os.environ, {"ML_PORT": "9001"}, clear=True
        ):
            path = Path(directory) / ".env"
            path.write_text("ML_PORT=9002\n", encoding="utf-8")
            load_environment(path)
            self.assertEqual(ServiceConfig.from_environment().port, 9001)

    def test_missing_file_does_not_fail(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            self.assertFalse(load_environment(Path(directory) / "missing.env"))

    def test_default_file_is_independent_of_working_directory(self) -> None:
        with TemporaryDirectory() as env_directory, TemporaryDirectory() as working_directory:
            path = Path(env_directory) / ".env"
            path.write_text("ML_PORT=9345\n", encoding="utf-8")
            previous = Path.cwd()
            try:
                os.chdir(working_directory)
                with patch.object(environment, "_ENV_FILE", path), patch.dict(
                    os.environ, {}, clear=True
                ):
                    load_environment()
                    self.assertEqual(os.environ["ML_PORT"], "9345")
            finally:
                os.chdir(previous)

    def test_repeated_loading_is_safe_and_does_not_replace_values(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            path = Path(directory) / ".env"
            path.write_text("ML_PORT=9456\n", encoding="utf-8")
            load_environment(path)
            os.environ["ML_PORT"] = "9457"
            load_environment(path)
            self.assertEqual(os.environ["ML_PORT"], "9457")

    def test_management_token_reaches_authorization(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory)
            secret = "test-only-management-token"
            path = root / ".env"
            path.write_text(f"ML_LEARNING_MANAGEMENT_TOKEN={secret}\n", encoding="utf-8")
            load_environment(path)
            config = replace(
                LearningConfig.from_environment(), state_directory=root / "state"
            )
            learning = LearningService(config)
            self.assertTrue(learning.authorized(secret))
            self.assertFalse(learning.authorized("wrong"))

    def test_management_token_is_redacted_from_configuration_representation(self) -> None:
        secret = "test-only-management-token"
        config = LearningConfig(management_token=secret)
        self.assertNotIn(secret, repr(config))

    def test_missing_dotenv_preserves_application_defaults(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            load_environment(Path(directory) / "missing.env")
            self.assertEqual(ServiceConfig.from_environment(), ServiceConfig())
            self.assertEqual(LearningConfig.from_environment(), LearningConfig())

    def test_persisted_learning_enablement_is_authoritative(self) -> None:
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory)
            state_directory = root / "state"
            AtomicJSONStore(state_directory, enabled_default=False)
            path = root / ".env"
            path.write_text("ML_LEARNING_ENABLED=true\n", encoding="utf-8")
            load_environment(path)
            config = replace(
                LearningConfig.from_environment(), state_directory=state_directory
            )
            self.assertTrue(config.enabled_default)
            self.assertFalse(LearningService(config).store.snapshot()["enabled"])

    def test_main_service_and_cli_load_the_same_file(self) -> None:
        from ml import main as service_main
        from ml.learning import cli

        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / ".env"
            path.write_text(
                "ML_PORT=9567\n"
                "ML_LEARNING_MANAGEMENT_TOKEN=entrypoint-test-token\n"
                f"ML_LEARNING_STATE_DIR={root / 'state'}\n",
                encoding="utf-8",
            )
            with patch.object(environment, "_ENV_FILE", path), patch.dict(
                os.environ, {}, clear=True
            ), patch("ml.main.create_classification_service") as create_service, patch(
                "ml.main.run_tcp_service", new_callable=AsyncMock
            ), patch("ml.main.get_logger"):
                self.assertEqual(service_main.main([]), 0)
                service_config = create_service.call_args.args[0]
            captured = []

            def learning_service(config):
                captured.append(config)
                instance = MagicMock()
                instance.status.return_value = {"enabled": False}
                return instance

            with patch.object(environment, "_ENV_FILE", path), patch.dict(
                os.environ, {}, clear=True
            ), patch("ml.learning.cli.LearningService", side_effect=learning_service), redirect_stdout(
                io.StringIO()
            ):
                self.assertEqual(cli.main(["status"]), 0)

            self.assertEqual(service_config.port, 9567)
            self.assertEqual(captured[0].management_token, "entrypoint-test-token")


if __name__ == "__main__":
    unittest.main()
