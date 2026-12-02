"""One log line per request, and the request ID in the response."""

import logging
import re
import time
import uuid
from typing import Any
from uuid import UUID

from fastapi import Request
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from journey_api.errors import error_response
from journey_api.logs import request_id_var

HEADER = "x-request-id"
HEALTH_ROUTE = "/api/health"
CLIENT_CLOSED = 499

# nginx's $request_id; anything else may be made up by a client, so it is replaced
_VALID_ID = re.compile(r"[0-9a-f]{32}")

logger = logging.getLogger("journey_api.request")


def set_log_user(request: Request, user_id: UUID) -> None:
    """Name the user in the request's log line, by UUID only."""
    request.state.user_id = str(user_id)


def request_id(scope: Scope) -> str:
    for name, value in scope["headers"]:
        if name == HEADER.encode():
            candidate = value.decode("latin-1")
            if _VALID_ID.fullmatch(candidate):
                return candidate
            break
    return uuid.uuid4().hex


class RequestLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        rid = request_id(scope)
        state: dict[str, Any] = scope.setdefault("state", {})
        state["request_id"] = rid
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[HEADER] = rid
            await send(message)

        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            await self.app(scope, receive, send_with_id)
        except Exception as error:
            if status is not None:
                # Too late for another answer: the server ends the response
                self._log(scope, state, status, start, logging.ERROR, exc_info=True)
                raise
            # Answered here, not raised: Starlette's ServerErrorMiddleware would answer in
            # text, then raise it again for uvicorn to print
            response = error_response(error, rid)
            level = logging.ERROR if response.status_code == 500 else logging.WARNING
            self._log(scope, state, response.status_code, start, level, exc_info=True)
            await response(scope, receive, send_with_id)
        except BaseException:
            # Cancelled, as when the client goes away: 499, as nginx calls it
            self._log(scope, state, status or CLIENT_CLOSED, start, logging.INFO, exc_info=False)
            raise
        else:
            self._log(scope, state, status or 500, start, logging.INFO, exc_info=False)
        finally:
            request_id_var.reset(token)

    def _log(
        self,
        scope: Scope,
        state: dict[str, Any],
        status: int,
        start: float,
        level: int,
        *,
        exc_info: bool,
    ) -> None:
        route = getattr(scope.get("route"), "path", None)
        if route == HEALTH_ROUTE and status < 400:
            return
        logger.log(
            level,
            "request",
            exc_info=exc_info,
            extra={
                "method": scope["method"],
                # The template, such as /api/entries/{entry_id}; None for an unmatched path,
                # which is never logged as it was sent
                "route": route,
                "status": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "user_id": state.get("user_id"),
            },
        )
