from ml.routing.contracts import Response
from ml.routing.router import error_response


class TrainingHandler:
    async def handle(self, data: object, /) -> Response:
        return error_response(
            "training",
            "NOT_IMPLEMENTED",
            "Training is not currently supported.",
        )
