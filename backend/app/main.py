import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import api_router
from app.core.api_defaults import ApiDefaultsMiddleware
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import RequestLogMiddleware, configure_logging
from app.core.metrics import MetricsMiddleware, start_metrics_server
from app.core.static_site import serve_static_site
from app.jobs.worker import run_worker
from app.services.live import hub


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    start_metrics_server(
        settings.metrics_port, process="api", environment=settings.environment, version=settings.app_version
    )
    hub.start()
    stop = threading.Event()
    worker = threading.Thread(target=run_worker, args=(stop,), name="worker")
    embedded = settings.worker_embedded
    if embedded:
        worker.start()
    try:
        yield
    finally:
        stop.set()
        if embedded:
            await asyncio.to_thread(worker.join)
        await hub.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Tahaqquq API",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.include_router(api_router)
    register_error_handlers(app)
    if settings.static_dir:
        serve_static_site(app, settings.static_dir, settings.public_url)
    app.add_middleware(ApiDefaultsMiddleware)
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(MetricsMiddleware)
    return app


app = create_app()
