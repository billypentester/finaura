import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from finura import __version__
from finura.api.errors import register_error_handlers
from finura.api.limits import BodySizeLimitMiddleware
from finura.api.v1.router import api_router
from finura.core.config import Settings, get_settings
from finura.core.logging import configure_logging

REQUEST_ID_HEADER = "X-Request-ID"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Finura API",
        version=__version__,
        description="PSX fundamental research: evidence, financial facts and research runs.",
        # Interactive docs are a development convenience, not a production surface.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    if not settings.api_principals:
        logging.getLogger(__name__).warning(
            "FINURA_API_PRINCIPALS is empty: protected endpoints will reject every request"
        )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_upload_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", REQUEST_ID_HEADER],
    )

    @app.middleware("http")
    async def assign_request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = str(uuid.uuid4())
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request.state.request_id
        return response

    register_error_handlers(app)
    app.include_router(api_router)
    return app
