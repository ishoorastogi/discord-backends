import ast
from dataclasses import FrozenInstanceError, fields
from pathlib import Path
import unittest

from ml.classification.contracts import (
    ClassificationResult,
    ClassificationService,
    InternshipRecord,
)
from ml.classification.models.contracts import ClassificationModel
from ml.classification.results.contracts import ModelPrediction
from ml.classification.tf_idf.contracts import FeatureMatrix, FeatureTransformer
from ml.classification.txt_processor.contracts import TextProcessor


class _Matrix:
    shape = (1, 2)


class _TextProcessor:
    def normalize_batch(self, roles, /):
        return tuple(role.strip().lower() for role in roles)


class _FeatureTransformer:
    def transform_batch(self, normalized_roles, /):
        return _Matrix()


class _Model:
    prediction = ModelPrediction(("software",), (0.8,), (0.5,), (True,))

    def predict_batch(self, features, /):
        return (self.prediction,)

    def predict_one(self, features, /):
        return self.prediction


class _Service:
    def classify_batch(self, internships, /):
        return tuple(
            ClassificationResult(record.id, _Model.prediction)
            for record in internships
        )

    def classify_one(self, internship, /):
        return ClassificationResult(internship.id, _Model.prediction)


class ContractTests(unittest.TestCase):
    def test_internship_fields_are_exact_and_ordered(self):
        self.assertEqual(
            [field.name for field in fields(InternshipRecord)],
            [
                "id",
                "company",
                "role",
                "location",
                "locations",
                "applicationUrl",
                "datePosted",
            ],
        )

    def test_contracts_support_structural_dependency_injection(self):
        self.assertIsInstance(_TextProcessor(), TextProcessor)
        self.assertIsInstance(_FeatureTransformer(), FeatureTransformer)
        self.assertIsInstance(_Matrix(), FeatureMatrix)
        self.assertIsInstance(_Model(), ClassificationModel)
        self.assertIsInstance(_Service(), ClassificationService)

    def test_results_preserve_input_ids_and_order(self):
        records = (
            InternshipRecord("2", "B", "Engineer", "X", ["X"], "b", 2),
            InternshipRecord("1", "A", "Analyst", "Y", ["Y"], "a", 1),
        )
        results = _Service().classify_batch(records)
        self.assertEqual(tuple(result.id for result in results), ("2", "1"))

    def test_prediction_values_are_category_aligned(self):
        prediction = ModelPrediction(
            ("software", "data"),
            (0.8, 0.3),
            (0.5, 0.6),
            (True, False),
        )
        self.assertEqual(prediction.categories[0], "software")
        with self.assertRaises(ValueError):
            ModelPrediction(("software",), (0.8, 0.3), (0.5,), (True,))

    def test_zero_feature_abstention_has_no_positive_decisions(self):
        prediction = ModelPrediction(
            ("software", "data"),
            (0.0, 0.0),
            (0.5, 0.6),
            (False, False),
            zero_feature_abstention=True,
        )
        self.assertTrue(prediction.zero_feature_abstention)
        with self.assertRaises(ValueError):
            ModelPrediction(("software",), (0.8,), (0.5,), (True,), True)

    def test_contract_values_are_immutable(self):
        record = InternshipRecord("1", "A", "Engineer", "X", ["X"], "a", 1)
        with self.assertRaises(FrozenInstanceError):
            record.role = "Changed"

    def test_contract_modules_do_not_depend_on_transport_or_artifacts(self):
        root = Path(__file__).parents[1]
        contract_files = [
            root / "classification" / "contracts.py",
            *root.glob("classification/**/contracts.py"),
        ]
        for contract_file in contract_files:
            tree = ast.parse(contract_file.read_text(), filename=str(contract_file))
            imported_modules = {
                node.module
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and node.module is not None
            }
            self.assertFalse(
                any(
                    module.startswith(("ml.tcp", "ml.artifact"))
                    for module in imported_modules
                )
            )


if __name__ == "__main__":
    unittest.main()
