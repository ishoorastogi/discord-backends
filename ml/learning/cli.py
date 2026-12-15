"""Independent backend management commands using the same service interfaces."""

import argparse
import json
import os
from pathlib import Path

from ml.config.environment import load_environment
from ml.config.settings import ServiceConfig
from ml.learning.config import LearningConfig
from ml.learning.orchestration import TrainingOrchestrator
from ml.learning.registry import ModelRegistry
from ml.learning.service import LearningService
from ml.learning.source_data import load_partition
from ml.main import create_classification_service


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage continuous learning without Discord")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status"); sub.add_parser("validate"); sub.add_parser("models")
    sub.add_parser("train")
    for name in ("promote", "rollback"):
        operation = sub.add_parser(name); operation.add_argument("model_version")
    review = sub.add_parser("review")
    review.add_argument("feedback_id"); review.add_argument("action", choices=("approve", "reject", "correct", "invalidate")); review.add_argument("--reason"); review.add_argument("--labels-json")
    sub.add_parser("backup-verify")
    return parser


def _authorized(learning: LearningService) -> bool:
    supplied = os.environ.get("ML_LEARNING_CLI_TOKEN")
    return learning.authorized(supplied)


def main(argv=None) -> int:
    load_environment()
    args = _parser().parse_args(argv)
    config = LearningConfig.from_environment()
    learning = LearningService(config)
    if args.command == "validate":
        result = {
            "stateFingerprint": learning.store.snapshot()["schemaVersion"],
            "originalTrainingExamples": len(load_partition(config.source_data_directory, "train")),
            "originalHeldoutExamples": len(load_partition(config.source_data_directory, "heldout")),
            "valid": True,
        }
        print(json.dumps(result, indent=2)); return 0
    if args.command == "backup-verify":
        backup = learning.store.backup_path
        if not backup.exists():
            print(json.dumps({"valid": False, "reason": "backup_not_present"})); return 1
        learning.store._read(backup)
        print(json.dumps({"valid": True, "path": str(backup)})); return 0
    if args.command == "status":
        print(json.dumps(learning.status(), indent=2)); return 0
    service_config = ServiceConfig.from_environment()
    inference = create_classification_service(service_config)
    registry = ModelRegistry(learning, inference, production_bundle=service_config.model_bundle_path, production_vectorizer=service_config.vectorizer_path)
    if args.command == "models":
        print(json.dumps(registry.models(), indent=2)); return 0
    if not _authorized(learning):
        raise SystemExit("state-changing commands require matching ML_LEARNING_MANAGEMENT_TOKEN and ML_LEARNING_CLI_TOKEN")
    orchestrator = TrainingOrchestrator(learning, registry)
    try:
        if args.command == "train": result = orchestrator.request(manual=True)
        elif args.command == "promote": result = registry.activate(args.model_version)
        elif args.command == "rollback": result = registry.activate(args.model_version, rollback=True)
        else:
            labels = json.loads(args.labels_json) if args.labels_json is not None else None
            result = learning.review_feedback(args.feedback_id, args.action, labels=labels, reason=args.reason)
        print(json.dumps(result, indent=2)); return 0
    finally:
        orchestrator.close()


if __name__ == "__main__":
    raise SystemExit(main())

