from pathlib import Path
import ast
import unittest

import joblib
import numpy as np
from scipy.sparse import csr_matrix
from scipy.special import expit

from ml.classification.models.log_reg.learner import (
    CustomLogisticRegressionLearner,
    LogisticRegressionTrainingConfig,
    loss_and_gradient,
)
from ml.learning.source_data import load_partition


ROOT = Path(__file__).parents[1]


class FrozenAcademicParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        examples = load_partition(ROOT / "learning" / "data", "train")
        vectorizer = joblib.load(ROOT / "artifact" / "data" / "vectorizer.joblib")["vectorizer"]
        cls.features = vectorizer.transform([item.text for item in examples])
        cls.labels = np.asarray([item.labels for item in examples], dtype=np.uint8)
        cls.original = joblib.load(ROOT / "artifact" / "data" / "logistic_regression" / "model.joblib")["state"]
        cls.learner = CustomLogisticRegressionLearner().fit(cls.features, cls.labels)

    def test_weights_biases_probabilities_and_classifications_match_frozen_original(self):
        state = self.learner.state
        np.testing.assert_allclose(state.weights, self.original["weights"], rtol=0, atol=1e-12)
        np.testing.assert_allclose(state.bias, self.original["bias"], rtol=0, atol=1e-12)
        expected = expit(self.features @ self.original["weights"] + self.original["bias"])
        np.testing.assert_allclose(self.learner.predict_probabilities(self.features), expected, rtol=0, atol=1e-12)

    def test_loss_trajectory_iterations_and_convergence_match_frozen_original(self):
        for actual, expected in zip(self.learner.state.diagnostics, self.original["diagnostics"], strict=True):
            self.assertEqual(actual.n_iter, expected["n_iter"])
            self.assertEqual(actual.converged, expected["converged"])
            self.assertEqual(actual.termination_reason, expected["termination_reason"])
            np.testing.assert_allclose(actual.loss_history, expected["loss_history"], rtol=0, atol=1e-12)
            self.assertAlmostEqual(actual.final_gradient_norm, expected["final_gradient_norm"], delta=1e-12)
            self.assertAlmostEqual(actual.final_update_norm, expected["final_update_norm"], delta=1e-12)


class MaskedLearnerTests(unittest.TestCase):
    def setUp(self):
        self.features = csr_matrix(np.asarray([
            [1.0, 0.2, -0.1], [0.3, 1.2, 0.4], [-0.8, 0.1, 1.1],
            [0.7, -0.6, 0.2], [-0.4, 0.9, -0.7], [1.3, 0.4, 0.8],
        ]))
        self.labels = np.asarray([
            [1, np.nan], [0, 1], [np.nan, 0], [1, 1], [0, np.nan], [np.nan, 0],
        ])
        self.config = LogisticRegressionTrainingConfig(max_iter=80, tol=1e-12)

    def test_masked_loss_and_gradients_equal_explicit_filtered_subsets(self):
        weights = np.asarray([[0.2, -0.3], [0.1, 0.4], [-0.2, 0.5]])
        bias = np.asarray([0.05, -0.1])
        losses, weight_gradient, bias_gradient = loss_and_gradient(
            self.features, self.labels, weights, bias, l2_strength=.001,
        )
        for category in range(2):
            mask = np.isfinite(self.labels[:, category])
            filtered = self.labels[mask, category:category + 1]
            expected = loss_and_gradient(
                self.features[mask], filtered,
                weights[:, category:category + 1], bias[category:category + 1],
                l2_strength=.001,
            )
            self.assertAlmostEqual(losses[category], expected[0][0], delta=1e-15)
            np.testing.assert_allclose(weight_gradient[:, category], expected[1][:, 0], rtol=0, atol=1e-15)
            self.assertAlmostEqual(bias_gradient[category], expected[2][0], delta=1e-15)

    def test_masked_training_matches_filtered_training_per_category(self):
        combined = CustomLogisticRegressionLearner(config=self.config).fit(self.features, self.labels)
        for category in range(2):
            mask = np.isfinite(self.labels[:, category])
            filtered = CustomLogisticRegressionLearner(config=self.config).fit(
                self.features[mask], self.labels[mask, category:category + 1],
            )
            np.testing.assert_allclose(combined.state.weights[:, category], filtered.state.weights[:, 0], rtol=0, atol=1e-14)
            self.assertAlmostEqual(combined.state.bias[category], filtered.state.bias[0], delta=1e-14)
            self.assertEqual(combined.state.diagnostics[category].resolved_count, int(mask.sum()))

    def test_regularization_matches_original_weight_only_formulation(self):
        weights = np.asarray([[.2, -.3], [.4, .1], [-.5, .6]])
        bias = np.asarray([.7, -.8])
        unregularized = loss_and_gradient(self.features, self.labels, weights, bias, l2_strength=0)
        regularized = loss_and_gradient(self.features, self.labels, weights, bias, l2_strength=.001)
        np.testing.assert_allclose(regularized[0] - unregularized[0], .5 * .001 * np.sum(weights * weights, axis=0), rtol=0, atol=1e-15)
        np.testing.assert_allclose(regularized[1] - unregularized[1], .001 * weights, rtol=0, atol=1e-15)
        np.testing.assert_array_equal(regularized[2], unregularized[2])

    def test_numerical_gradient_check_with_masks(self):
        weights = np.asarray([[.2, -.3], [.4, .1], [-.5, .6]], dtype=float)
        bias = np.asarray([.07, -.08], dtype=float)
        losses, weight_gradient, bias_gradient = loss_and_gradient(self.features, self.labels, weights, bias)
        epsilon = 1e-6
        for row, category in ((0, 0), (2, 1)):
            plus, minus = weights.copy(), weights.copy()
            plus[row, category] += epsilon; minus[row, category] -= epsilon
            numeric = (
                loss_and_gradient(self.features, self.labels, plus, bias)[0][category]
                - loss_and_gradient(self.features, self.labels, minus, bias)[0][category]
            ) / (2 * epsilon)
            self.assertAlmostEqual(numeric, weight_gradient[row, category], delta=1e-9)
        for category in range(2):
            plus, minus = bias.copy(), bias.copy()
            plus[category] += epsilon; minus[category] -= epsilon
            numeric = (
                loss_and_gradient(self.features, self.labels, weights, plus)[0][category]
                - loss_and_gradient(self.features, self.labels, weights, minus)[0][category]
            ) / (2 * epsilon)
            self.assertAlmostEqual(numeric, bias_gradient[category], delta=1e-9)

    def test_numerical_stability_and_support_failures(self):
        large = csr_matrix([[1e6, -1e6], [-1e6, 1e6]])
        labels = np.asarray([[1.0], [0.0]])
        loss, gradient, bias = loss_and_gradient(large, labels, np.asarray([[1e3], [-1e3]]), np.asarray([1e3]))
        self.assertTrue(np.isfinite(loss).all() and np.isfinite(gradient).all() and np.isfinite(bias).all())
        with self.assertRaisesRegex(ValueError, "resolved"):
            CustomLogisticRegressionLearner().fit(self.features, np.full((6, 1), np.nan))
        with self.assertRaisesRegex(ValueError, "positive and negative"):
            CustomLogisticRegressionLearner(config=self.config).fit(
                self.features, np.ones((6, 1)), require_two_classes=True,
            )

    def test_continuous_training_has_no_sklearn_logistic_fallback(self):
        path = ROOT / "learning" / "training.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imports = {
            node.module for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module is not None
        }
        self.assertNotIn("sklearn.linear_model", imports)


if __name__ == "__main__":
    unittest.main()

