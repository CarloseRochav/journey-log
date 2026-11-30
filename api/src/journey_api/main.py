from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from journey_api.auth.router import public_router as auth_public_router
from journey_api.auth.router import router as auth_router
from journey_api.config import load_settings
from journey_api.db import create_pool
from journey_api.health.router import router as health_router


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


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """The default without the input: it can be a password, or text that UTF-8 cannot hold."""
    detail = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
    return JSONResponse({"detail": detail}, status.HTTP_422_UNPROCESSABLE_CONTENT)
