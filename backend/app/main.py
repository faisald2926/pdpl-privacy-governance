"""ASGI application factory: `uvicorn --factory app.main:create_app`."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app import __version__
from app.core.config import Settings, get_settings
from app.core.db import Database
from app.core.dependencies import PlatformContext, RegistryDep, SessionDep
from app.core.errors import ApiError, install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.registry import ModuleRegistry
from app.platform import api_router


def module_enabled_guard(key: str) -> Callable[[SessionDep, RegistryDep], None]:
    """Router dependency: a disabled module's API answers 404 `module_disabled`."""

    def guard(session: SessionDep, registry: RegistryDep) -> None:
        if not registry.is_enabled(session, key):
            raise ApiError(404, "module_disabled", {"module": key})

    return guard


def create_app(
    settings: Settings | None = None,
    *,
    registry: ModuleRegistry | None = None,
    db: Database | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)
    registry = registry or ModuleRegistry.discover(settings)
    database = db or Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        database.dispose()

    docs = settings.environment != "production"
    app = FastAPI(
        title=settings.platform_name_en,
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if docs else None,
        openapi_url="/api/openapi.json" if docs else None,
        redoc_url=None,
    )
    app.state.platform = PlatformContext(settings=settings, db=database, registry=registry)
    install_error_handlers(app)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(api_router, prefix="/api")
    for spec in registry.modules:
        guard = [Depends(module_enabled_guard(spec.key))]
        if spec.router is not None:
            app.include_router(spec.router, prefix=f"/api/m/{spec.key}", dependencies=guard)
    return app
