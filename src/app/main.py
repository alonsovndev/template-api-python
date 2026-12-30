from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings, load_settings
from app.container import ApplicationContainer
from app.features.health.presentation.router import router
from app.shared.logging import configure_logging
from app.shared.presentation.openapi import document_problem_responses
from app.shared.presentation.problems import register_problem_handlers
from app.shared.presentation.request_context import (
    ProblemCORSMiddleware,
    RequestContextMiddleware,
    UnexpectedErrorMiddleware,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        container = ApplicationContainer(settings)
        application.state.container = container
        configure_logging(settings)
        try:
            container.start()
            yield
        finally:
            await container.close()

    docs_enabled = settings.environment in {"local", "container"}
    application = FastAPI(
        title=settings.app.name,
        version=settings.app.version,
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    application.add_middleware(UnexpectedErrorMiddleware)
    if settings.cors.allowed_origins:
        application.add_middleware(
            ProblemCORSMiddleware,
            allow_origins=list(settings.cors.allowed_origins),
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )
    application.add_middleware(RequestContextMiddleware)
    register_problem_handlers(application)
    application.include_router(router)
    document_problem_responses(application)
    return application
