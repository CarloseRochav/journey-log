from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.routing import APIRoute

from journey_api.config import load_settings
from journey_api.db import create_pool
from journey_api.health.router import router as health_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # Settings are read here, so importing the app needs no environment
    pool = create_pool(load_settings().database_url.get_secret_value())
    # Without waiting: the API starts, and reports 503, while the database is down
    await pool.open(wait=False)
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
