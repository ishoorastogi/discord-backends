import argparse
import asyncio
from collections.abc import Sequence
import signal

from shared.logs.log_config import get_logger

from ml.artifact.loader import load_artifacts
from ml.classification.contracts import InternshipRecord
from ml.classification.models.log_reg.classifier import LogisticRegressionClassifier
from ml.classification.service import InternshipClassificationService
from ml.classification.tf_idf.transformer import FrozenTfidfTransformer
from ml.classification.txt_processor.processor import TextProcessor
from ml.config.environment import load_environment
from ml.config.settings import ServiceConfig
from ml.learning.config import LearningConfig
from ml.learning.orchestration import TrainingOrchestrator
from ml.learning.registry import ModelRegistry
from ml.learning.service import LearningService
from ml.routing.execution import InferenceExecutor
from ml.routing.handlers.internship import InternshipHandler
from ml.routing.handlers.learning import LearningHandler
from ml.routing.handlers.training import TrainingHandler
from ml.routing.router import Router
from ml.tcp.server import TCPServer


def create_classification_service(
    config: ServiceConfig | None = None,
) -> InternshipClassificationService:
    """Verify artifacts once and compose an initialized production service."""
    settings = config or ServiceConfig.from_environment()
    artifacts = load_artifacts(settings.model_bundle_path, settings.vectorizer_path)
    transformer = FrozenTfidfTransformer(
        artifacts.vectorizer,
        feature_count=artifacts.metadata["feature_count"],
    )
    state = artifacts.model
    model = LogisticRegressionClassifier(
        categories=state.categories,
        thresholds=state.thresholds,
        weights=state.weights,
        bias=state.bias,
        constant_mask=state.constant_mask,
        constant_values=state.constant_values,
    )
    return InternshipClassificationService(
        TextProcessor(),
        transformer,
        model,
        max_batch_size=settings.max_batch_size,
        model_version=str(artifacts.metadata.get("experiment_id", "unknown")),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run or smoke-test the ML TCP service")
    parser.add_argument(
        "--smoke-test",
        metavar="ROLE",
        help="classify one synthetic internship role after startup verification",
    )
    return parser


def create_router(
    service: InternshipClassificationService,
    config: ServiceConfig,
    *,
    learning: LearningService | None = None,
    orchestrator: TrainingOrchestrator | None = None,
    registry: ModelRegistry | None = None,
) -> tuple[Router, InferenceExecutor]:
    executor = InferenceExecutor(config.max_inference_operations)
    handlers = {
            "internship": InternshipHandler(
                service,
                executor,
                max_batch_size=config.max_batch_size,
            ),
            "training": TrainingHandler(),
    }
    if learning is not None:
        for tag in (
            "learning_candidate", "learning_candidate_confirm", "learning_candidate_cancel",
            "learning_feedback", "learning_status", "learning_enable", "learning_disable",
            "learning_train", "learning_models", "learning_promote", "learning_rollback",
            "learning_feedback_review", "learning_events",
        ):
            handlers[tag] = LearningHandler(tag, learning, orchestrator=orchestrator, registry=registry)
    router = Router(handlers)
    return router, executor


async def run_tcp_service(
    service: InternshipClassificationService,
    config: ServiceConfig,
) -> None:
    logger = get_logger("ml.tcp")
    learning = LearningService(LearningConfig.from_environment())
    registry = ModelRegistry(
        learning, service,
        production_bundle=config.model_bundle_path,
        production_vectorizer=config.vectorizer_path,
    )
    orchestrator = TrainingOrchestrator(learning, registry)
    router, executor = create_router(
        service, config, learning=learning, orchestrator=orchestrator, registry=registry
    )
    server = TCPServer(router, config, logger)
    stop_requested = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed_signals: list[signal.Signals] = []
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop_requested.set)
            installed_signals.append(signum)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        await server.start()
        await stop_requested.wait()
    finally:
        for signum in installed_signals:
            loop.remove_signal_handler(signum)
        await server.stop()
        remaining = await executor.close(config.shutdown_timeout)
        orchestrator.close()
        if remaining:
            logger.warning(
                "ML shutdown completed with active inference operations count=%d",
                remaining,
            )


def main(argv: Sequence[str] | None = None) -> int:
    load_environment()
    arguments = _parser().parse_args(argv)
    settings = ServiceConfig.from_environment()
    logger = get_logger("ml")
    service = create_classification_service(settings)
    logger.info("ML service initialized and artifacts verified")
    if arguments.smoke_test is None:
        try:
            asyncio.run(run_tcp_service(service, settings))
        except KeyboardInterrupt:
            pass
        return 0
    result = service.classify_one(
        InternshipRecord(
            id="smoke-test",
            company="",
            role=arguments.smoke_test,
            location="",
            locations=[],
            applicationUrl="",
            datePosted=0,
        )
    )
    prediction = result.prediction
    logger.info(
        "ML smoke test completed id=%s status=%s selected_category_count=%d",
        result.id,
        prediction.status.value,
        len(prediction.selected_categories),
    )
    print(f"id={result.id}")
    print(f"status={prediction.status.value}")
    print(f"selected_categories={','.join(prediction.selected_categories)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
