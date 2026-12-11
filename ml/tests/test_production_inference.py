from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from scipy.sparse import csr_matrix, isspmatrix_csr
from scipy.special import expit

from ml.artifact.loader import (
    ArtifactVerificationError,
    EXPECTED_BUNDLE_CHECKSUMS,
    EXPECTED_VECTORIZER_SHA256,
    file_sha256,
    load_artifacts,
)
from ml.classification.contracts import InternshipRecord
from ml.classification.models.log_reg.classifier import LogisticRegressionClassifier
from ml.classification.results.contracts import PredictionStatus
from ml.classification.tf_idf.transformer import FrozenTfidfTransformer
from ml.classification.txt_processor.processor import TextProcessor
from ml.config.settings import ServiceConfig
from ml.main import create_classification_service
from ml import main as application


class ProductionInferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = ServiceConfig()
        cls.artifacts = load_artifacts(
            cls.config.model_bundle_path,
            cls.config.vectorizer_path,
        )

    def test_text_processing_preserves_frozen_title_only_behavior(self):
        processor = TextProcessor()
        roles = (
            "Ｓｏｆｔｗａｒｅ Engineer Intern — C++, C#, .NET, Node.js,"
            " F#, ASP.NET, Vue.js & C++20 / Machine\nLearning!",
            "  CAFE\u0301\u00a0/ हिंदी  ",
        )
        expected = (
            "software engineer intern c++ c# .net node.js f# asp.net vue.js c++20 machine learning",
            "café हिंदी",
        )
        self.assertEqual(processor.normalize_batch(roles), expected)
        self.assertEqual(processor.normalize_one(roles[0]), expected[0])

    def test_frozen_vectorizer_is_sparse_ordered_and_handles_empty_batches(self):
        transformer = FrozenTfidfTransformer(
            self.artifacts.vectorizer,
            feature_count=850,
        )
        features = transformer.transform_batch(("software engineer intern", "unseen_term"))
        self.assertTrue(isspmatrix_csr(features))
        self.assertEqual(features.shape, (2, 850))
        self.assertEqual(features[1].nnz, 0)
        self.assertEqual(transformer.transform_batch(()).shape, (0, 850))
        self.assertEqual(len(transformer.feature_names), 850)

    def test_model_scores_match_persisted_parameter_equation_exactly(self):
        state = self.artifacts.model
        model = self._model()
        transformer = FrozenTfidfTransformer(self.artifacts.vectorizer, feature_count=850)
        features = transformer.transform_batch(
            ("software engineer intern", "machine learning data science intern")
        )
        logits = features @ state.weights + state.bias
        expected = expit(logits)
        expected[:, state.constant_mask] = state.constant_values[state.constant_mask]
        np.testing.assert_array_equal(model.predict_scores(features), expected)

    def test_training_only_fixture_preserves_scores_and_decisions(self):
        processed_training_roles = (
            "firmware engineer intern co op",
            "hardware design verification engineer co op intern",
            "firmware engineer intern co op",
            "hardware design verification engineer co op intern",
            "hardware design verification engineer intern co op",
        )
        transformer = FrozenTfidfTransformer(self.artifacts.vectorizer, feature_count=850)
        model = self._model()
        features = transformer.transform_batch(processed_training_roles)
        stored = np.load(
            self.config.model_bundle_path / "training_predictions.npz",
            allow_pickle=False,
        )
        np.testing.assert_allclose(
            model.predict_scores(features),
            stored["scores"][:5],
            rtol=1.1e-15,
            atol=3.4e-16,
        )
        np.testing.assert_array_equal(
            model.predict_decisions(features),
            stored["predictions"][:5],
        )

    def test_threshold_comparison_is_inclusive_and_zero_rows_abstain(self):
        model = LogisticRegressionClassifier(
            categories=("category",),
            thresholds=np.array([0.5]),
            weights=np.array([[0.0]]),
            bias=np.array([0.0]),
            constant_mask=np.array([False]),
            constant_values=np.array([0.0]),
        )
        selected = model.predict_one(csr_matrix([[1.0]]))
        self.assertEqual(selected.scores, (0.5,))
        self.assertEqual(selected.decisions, (True,))
        self.assertEqual(selected.status, PredictionStatus.CLASSIFIED)
        abstained = model.predict_one(csr_matrix(([0.0], ([0], [0])), shape=(1, 1)))
        self.assertEqual(abstained.status, PredictionStatus.ZERO_FEATURE_ABSTENTION)
        self.assertEqual(abstained.scores, (0.0,))
        self.assertEqual(abstained.decisions, (False,))

    def test_valid_prediction_can_select_no_categories(self):
        model = LogisticRegressionClassifier(
            categories=("category",),
            thresholds=np.array([1.0]),
            weights=np.array([[0.0]]),
            bias=np.array([0.0]),
            constant_mask=np.array([False]),
            constant_values=np.array([0.0]),
        )
        prediction = model.predict_one(csr_matrix([[1.0]]))
        self.assertEqual(prediction.status, PredictionStatus.NO_CATEGORIES)
        self.assertEqual(prediction.selected_categories, ())
        self.assertFalse(prediction.zero_feature_abstention)

    def test_single_batch_and_empty_inference(self):
        model = self._model()
        transformer = FrozenTfidfTransformer(self.artifacts.vectorizer, feature_count=850)
        features = transformer.transform_batch(("software intern", "!!!"))
        batch = model.predict_batch(features)
        self.assertEqual(model.predict_one(features[:1]), batch[0])
        self.assertEqual(model.predict_one(features[1:]), batch[1])
        self.assertEqual(model.predict_batch(features[:0]), ())

    def test_service_preserves_ids_order_and_ignores_non_role_fields(self):
        service = create_classification_service(self.config)
        records = (
            InternshipRecord("2", "A", "Software Intern", "X", ["X"], "a", 1),
            InternshipRecord("1", "B", "Software Intern", "Y", ["Y"], "b", 2),
        )
        results = service.classify_batch(records)
        self.assertEqual(tuple(result.id for result in results), ("2", "1"))
        self.assertEqual(results[0].prediction, results[1].prediction)
        self.assertEqual(service.classify_one(records[0]), results[0])
        self.assertEqual(service.classify_batch(()), ())

    def test_invalid_batch_fails_without_dropping_records(self):
        service = create_classification_service(self.config)
        valid = InternshipRecord("1", "A", "Intern", "X", [], "a", 1)
        with self.assertRaisesRegex(TypeError, "index 1"):
            service.classify_batch((valid, object()))
        with self.assertRaises(TypeError):
            service.classify_batch("not a record batch")
        with self.assertRaises(TypeError):
            InternshipRecord("1", "A", "Intern", "X", [1], "a", 1)

    def test_artifact_inventory_and_checksums_are_frozen(self):
        bundle = self.config.model_bundle_path
        for name, expected in EXPECTED_BUNDLE_CHECKSUMS.items():
            self.assertEqual(file_sha256(bundle / name), expected)
        self.assertEqual(file_sha256(self.config.vectorizer_path), EXPECTED_VECTORIZER_SHA256)

    def test_application_uses_shared_logger_without_logging_role_text(self):
        logger = unittest.mock.Mock()
        with patch.object(application, "get_logger", return_value=logger):
            self.assertEqual(application.main(("--smoke-test", "Private Role Text")), 0)
        messages = " ".join(call.args[0] for call in logger.info.call_args_list)
        self.assertNotIn("Private Role Text", messages)
        self.assertIn("ML service initialized", messages)
        self.assertIn("ML smoke test completed", messages)

    def test_corrupt_and_unexpected_artifacts_fail_before_use(self):
        test_root = Path(__file__).parent
        with TemporaryDirectory(dir=test_root) as temporary:
            copied = Path(temporary) / "bundle"
            shutil.copytree(self.config.model_bundle_path, copied)
            model = copied / "model.joblib"
            model.write_bytes(model.read_bytes() + b"corrupt")
            with self.assertRaisesRegex(ArtifactVerificationError, "checksum mismatch"):
                load_artifacts(copied, self.config.vectorizer_path)

        with TemporaryDirectory(dir=test_root) as temporary:
            copied = Path(temporary) / "bundle"
            shutil.copytree(self.config.model_bundle_path, copied)
            (copied / "unexpected").write_text("unexpected")
            with self.assertRaisesRegex(ArtifactVerificationError, "unexpected"):
                load_artifacts(copied, self.config.vectorizer_path)

    def _model(self):
        state = self.artifacts.model
        return LogisticRegressionClassifier(
            categories=state.categories,
            thresholds=state.thresholds,
            weights=state.weights,
            bias=state.bias,
            constant_mask=state.constant_mask,
            constant_values=state.constant_values,
        )


if __name__ == "__main__":
    unittest.main()
