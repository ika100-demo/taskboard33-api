"""FastAPI entry point for taskboard33-api."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__, tasks
from .db import Database, DatabaseUnavailable, get_database
from .logging_config import configure_logging
from .metrics import MetricsMiddleware
from .tasks.errors import validation_exception_handler
from .tracing import configure_tracing, tracing_enabled

configure_logging(level=os.environ.get("LOG_LEVEL", "INFO"))
if tracing_enabled():
    configure_tracing()

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Create the schema at startup; an unreachable database is retried on first use."""
    try:
        await get_database().ensure_schema()
    except DatabaseUnavailable:
        logger.warning("schema_init_deferred")
    yield


app = FastAPI(title="taskboard33-api", version=__version__, lifespan=lifespan)
app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]


async def database_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    """Answer 503 when the database cannot be reached in time."""
    return JSONResponse(
        status_code=503, content={"detail": "The database is unavailable. Try again later."}
    )


app.add_exception_handler(DatabaseUnavailable, database_unavailable_handler)
app.add_middleware(MetricsMiddleware)
if tracing_enabled():
    FastAPIInstrumentor.instrument_app(app)
app.include_router(tasks.router)


class HealthResponse(BaseModel):
    status: str


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe — returns 200 as long as the process is responding."""
    return HealthResponse(status="ok")


@app.get("/ready", response_model=HealthResponse)
async def ready(db: Annotated[Database, Depends(get_database)]) -> Response:
    """Readiness probe — 200 when the database answers, 503 otherwise."""
    if await db.ping():
        return JSONResponse(status_code=200, content={"status": "ready"})
    return JSONResponse(status_code=503, content={"status": "unavailable"})


@app.get("/ping")
def ping() -> dict[str, str]:
    """Simple ping endpoint."""
    return {"pong": "taskboard33-api"}


@app.get("/metrics")
def metrics() -> Response:
    """Prometheus scrape endpoint."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
