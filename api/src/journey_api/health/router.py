from fastapi import APIRouter, Response, status

from journey_api.db import PoolDep
from journey_api.health.schemas import Health
from journey_api.health.service import database_is_healthy

router = APIRouter(prefix="/api/health", tags=["health"])


# Public: it stays without authentication, so it returns nothing but these two fields
@router.get(
    "",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": Health,
            "description": "The database is unavailable",
        }
    },
)
async def get_health(pool: PoolDep, response: Response) -> Health:
    if await database_is_healthy(pool):
        return Health(status="ok", db="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Health(status="degraded", db="unavailable")
