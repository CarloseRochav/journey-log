from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from journey_api.abstinence.router import router as abstinence_router
from journey_api.analytics.router import router as analytics_router
from journey_api.auth.router import public_router as auth_public_router
from journey_api.auth.router import router as auth_router
from journey_api.config import load_settings
from journey_api.db import create_pool
from journey_api.entries.router import router as entries_router
from journey_api.export.router import router as export_router
from journey_api.health.router import router as health_router
from journey_api.kpis.router import router as kpis_router
from journey_api.metrics.router import router as metrics_router
from journey_api.request_log import RequestLogMiddleware
from journey_api.study.note_router import router as study_note_router
from journey_api.study.router import router as study_router
from journey_api.study.stats_router import router as study_stats_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # Settings are read here, so importing the app needs no environment
    settings = load_settings()
    pool = create_pool(settings.database_url.get_secret_value())
    # Without waiting: the API starts, and reports 503, while the database is down
    await pool.open(wait=False)
    app.state.settings = settings
    app.state.pool = pool
    try:
        yield
    finally:
        await pool.close()


def operation_id(route: APIRoute) -> str:
    """The route function's name, which also names the generated client's functions."""
    return route.name


app = FastAPI(
    title="Journey Log API",
    lifespan=lifespan,
    generate_unique_id_function=operation_id,
)
app.include_router(health_router)
app.include_router(auth_public_router)
app.include_router(auth_router)
app.include_router(metrics_router)
app.include_router(analytics_router)
app.include_router(kpis_router)
app.include_router(entries_router)
app.include_router(abstinence_router)
app.include_router(export_router)
app.include_router(study_router)
app.include_router(study_note_router)
app.include_router(study_stats_router)
# Inside Starlette's ServerErrorMiddleware: it answers an unexpected error itself, with a
# 500, or a 503 when the database cannot be reached
app.add_middleware(RequestLogMiddleware)

# What app.* functions raise on purpose, with a code as the message
EXPECTED_ERRORS = {
    "JL409": status.HTTP_409_CONFLICT,
    "JL422": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


@app.exception_handler(psycopg.DatabaseError)
async def database_error(request: Request, error: psycopg.DatabaseError) -> JSONResponse:
    """Expected ones become a response; get_conn has rolled back by now. Others go on to
    RequestLogMiddleware, which answers 500 or 503."""
    status_code = EXPECTED_ERRORS.get(error.sqlstate or "")
    if status_code is None:
        raise error
    return JSONResponse({"detail": error.diag.message_primary}, status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """The default without the input: it can be a password, or text that UTF-8 cannot hold."""
    detail = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
    return JSONResponse({"detail": detail}, status.HTTP_422_UNPROCESSABLE_CONTENT)
