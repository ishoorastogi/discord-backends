import os
import unittest
from unittest.mock import patch

from ml.config.settings import ServiceConfig


class TCPConfigurationTests(unittest.TestCase):
    def test_defaults(self):
        config = ServiceConfig()
        self.assertEqual(config.bind_address, "127.0.0.1")
        self.assertEqual(config.port, 8765)
        self.assertEqual(config.max_request_size, 16 * 1024 * 1024)
        self.assertEqual(config.max_response_size, 16 * 1024 * 1024)
        self.assertEqual(config.max_batch_size, 10_000)
        self.assertEqual(config.max_connections, 32)
        self.assertEqual(config.max_inference_operations, 1)

    def test_rejects_public_binding_and_invalid_limits(self):
        invalid = (
            {"bind_address": "0.0.0.0"},
            {"bind_address": "example.com"},
            {"port": -1},
            {"port": 65_536},
            {"max_request_size": 0},
            {"max_batch_size": 0},
            {"max_connections": True},
            {"read_timeout": float("inf")},
            {"request_timeout": 0},
        )
        for values in invalid:
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    ServiceConfig(**values)

    def test_environment_configuration(self):
        values = {
            "ML_BIND_ADDRESS": "127.0.0.2",
            "ML_PORT": "9000",
            "ML_MAX_REQUEST_SIZE": "1024",
            "ML_MAX_RESPONSE_SIZE": "2048",
            "ML_MAX_BATCH_SIZE": "12",
            "ML_MAX_CONNECTIONS": "3",
            "ML_MAX_INFERENCE_OPERATIONS": "2",
            "ML_READ_TIMEOUT": "4",
            "ML_WRITE_TIMEOUT": "5",
            "ML_REQUEST_TIMEOUT": "6",
            "ML_SHUTDOWN_TIMEOUT": "7",
        }
        with patch.dict(os.environ, values, clear=False):
            config = ServiceConfig.from_environment()
        self.assertEqual(config.bind_address, "127.0.0.2")
        self.assertEqual(config.port, 9000)
        self.assertEqual(config.max_request_size, 1024)
        self.assertEqual(config.max_response_size, 2048)
        self.assertEqual(config.max_batch_size, 12)
        self.assertEqual(config.max_connections, 3)
        self.assertEqual(config.max_inference_operations, 2)
        self.assertEqual(config.read_timeout, 4.0)
        self.assertEqual(config.shutdown_timeout, 7.0)


if __name__ == "__main__":
    unittest.main()
