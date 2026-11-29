from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from journey_api.config import get_settings

app = FastAPI(title=get_settings().app_name)


class Ping(BaseModel):
    status: Literal["ok"]


# Temporary: replaced by GET /api/health in slice 03
@app.get("/api/ping")
async def ping() -> Ping:
    return Ping(status="ok")
