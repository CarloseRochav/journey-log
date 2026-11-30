from fastapi import APIRouter, Depends, HTTPException, Response, status

from journey_api.auth.deps import (
    COOKIE_NAME,
    CurrentUser,
    DbConn,
    SessionToken,
    current_user,
)
from journey_api.auth.schemas import Credentials, InvalidCredentials, NotAuthenticated, UserOut
from journey_api.auth.service import log_in, log_out
from journey_api.config import SettingsDep
from journey_api.db import PoolDep

# The most that browsers keep; the server decides when the session ends
COOKIE_MAX_AGE = 400 * 24 * 60 * 60

public_router = APIRouter(prefix="/api/auth", tags=["auth"])
router = APIRouter(
    prefix="/api/auth",
    tags=["auth"],
    dependencies=[Depends(current_user)],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": NotAuthenticated,
            "description": "There is no session, or it has ended",
        }
    },
)


@public_router.post(
    "/login",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": InvalidCredentials,
            "description": "Unknown email or wrong password",
        }
    },
)
async def login(
    credentials: Credentials, pool: PoolDep, settings: SettingsDep, response: Response
) -> UserOut:
    result = await log_in(pool, credentials.email, credentials.password)
    if result is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_credentials")
    user, token = result
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=COOKIE_MAX_AGE,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return UserOut(email=user.email, timezone=user.timezone)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    token: SessionToken, conn: DbConn, settings: SettingsDep, response: Response
) -> None:
    assert token is not None  # noqa: S101  # the router's current_user has checked it
    await log_out(conn, token)
    response.delete_cookie(
        COOKIE_NAME, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax"
    )


@router.get("/me")
async def get_me(user: CurrentUser) -> UserOut:
    return UserOut(email=user.email, timezone=user.timezone)
