from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from ml.classification.models.categories import CATEGORIES
from ml.learning.config import LearningConfig
from ml.learning.training import calibrate_thresholds, masked_metrics, training_rows
from ml.learning.training import train_candidate
from ml.learning.service import LearningService, LearningError
from ml.learning.registry import ModelRegistry
from ml.learning.orchestration import TrainingOrchestrator
from ml.main import create_classification_service
from ml.config.settings import ServiceConfig


SOURCE = Path(__file__).parents[1] / "learning" / "data"


class TrainingCorrectnessTests(unittest.TestCase):
    def test_cumulative_original_training_and_masked_feedback(self):
        labels = {category: 0 for category in CATEGORIES}
        labels[CATEGORIES[0]] = 1
        labels[CATEGORIES[1]] = None
        record = {
            "labels": labels, "titleGroup": "feedback-group",
            "payload": {"title": "Cumulative Novel Internship"},
        }
        texts, matrix, groups = training_rows(
            LearningConfig(source_data_directory=SOURCE), {"feedback": record}
        )
        self.assertEqual(len(texts), 349)
        self.assertTrue(np.isnan(matrix[-1, 1]))
        self.assertEqual(groups[-1], "feedback-group")

    def test_masked_metrics_do_not_treat_unresolved_as_negative(self):
        labels = np.full((2, len(CATEGORIES)), np.nan)
        labels[0, 0], labels[1, 0] = 1, 0
        predicted = np.ones(labels.shape, dtype=bool)
        metrics = masked_metrics(labels, predicted)
        self.assertEqual(metrics["resolvedLabels"], 2)
        self.assertEqual(metrics["categories"][0]["precision"], .5)
        self.assertEqual(metrics["hammingLoss"], .5)

    def test_group_calibration_produces_all_thresholds(self):
        texts = [f"novel role {index}" for index in range(12)]
        labels = np.asarray([[index % 2 for _ in CATEGORIES] for index in range(12)], dtype=float)
        groups = [f"g{index}" for index in range(12)]
        thresholds, report = calibrate_thresholds(
            texts, labels, groups,
            LearningConfig(source_data_directory=SOURCE, calibration_folds=3, max_tfidf_features=40),
        )
        self.assertEqual(thresholds.shape, (len(CATEGORIES),))
        self.assertEqual(report["folds"], 3)
        self.assertTrue(np.isfinite(thresholds).all())

    def test_real_candidate_artifact_activation_and_rollback(self):
        root = Path(__file__).parents[1]
        with TemporaryDirectory(dir=Path(__file__).parent) as directory:
            directory = Path(directory)
            config = LearningConfig(
                source_data_directory=SOURCE, state_directory=directory / "state",
                random_exploration_probability=0,
            )
            learning = LearningService(config)
            inference = create_classification_service(ServiceConfig())
            registry = ModelRegistry(
                learning, inference,
                production_bundle=ServiceConfig().model_bundle_path,
                production_vectorizer=ServiceConfig().vectorizer_path,
            )
            original = inference.model_version
            candidate = train_candidate(
                {"snapshotId": "activation-test", "acceptedTraining": {}, "acceptedEvaluation": {}},
                config, directory / "state" / "models",
            )
            report = {
                "outcome": "promotion_eligible", "promotionEligible": True,
                "promotion": {"candidate": {"categories": [{} for _ in CATEGORIES]}},
            }
            registry.register_candidate(candidate, report)
            with patch.object(registry, "_pipeline", side_effect=RuntimeError("synthetic load failure")):
                with self.assertRaises(LearningError):
                    registry.activate(candidate["modelVersion"])
            self.assertEqual(inference.model_version, original)
            with learning.store.transaction() as state:
                state["registry"]["models"][candidate["modelVersion"]]["state"] = "promotion_eligible"
            registry.activate(candidate["modelVersion"])
            self.assertEqual(inference.model_version, candidate["modelVersion"])
            registry.activate(original, rollback=True)
            self.assertEqual(inference.model_version, original)


class OrchestrationTests(unittest.TestCase):
    def test_fourteen_do_not_trigger_fifteen_create_one_snapshot(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as directory:
            config = LearningConfig(source_data_directory=SOURCE, state_directory=Path(directory))
            learning = LearningService(config)
            learning.set_enabled(True)
            inference = create_classification_service(ServiceConfig())
            registry = ModelRegistry(learning, inference, production_bundle=ServiceConfig().model_bundle_path, production_vectorizer=ServiceConfig().vectorizer_path)
            orchestrator = TrainingOrchestrator(learning, registry)
            try:
                with learning.store.transaction() as state:
                    state["acceptedTraining"] = {str(index): {"value": index} for index in range(14)}
                self.assertIsNone(orchestrator.maybe_start())
                with learning.store.transaction() as state:
                    state["acceptedTraining"]["14"] = {"value": 14}
                with patch.object(orchestrator, "_submit") as submit:
                    job = orchestrator.maybe_start()
                self.assertIsNotNone(job)
                submit.assert_called_once()
                self.assertEqual(learning.status()["newTrainingEligibleExamples"], 0)
                with self.assertRaises(LearningError):
                    orchestrator.request(manual=False)
            finally:
                orchestrator.close()


if __name__ == "__main__":
    unittest.main()

