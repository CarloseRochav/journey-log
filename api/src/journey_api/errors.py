"""The answer to an error that no handler answered: 503 for an outage, else 500."""

import psycopg
from fastapi import status
from fastapi.responses import JSONResponse

# The pool's reconnect_timeout: by then it has tried to connect again
RETRY_AFTER_SECONDS = 5


def is_unavailable(error: BaseException) -> bool:
    """The connection failed, not the query: a retry can fix it.

    An OperationalError (PoolTimeout is one) without a SQLSTATE comes from the client side
    of the connection. Classes 08 and 57P are the server's connection errors. Other
    OperationalErrors, such as 55P03 lock_not_available or 57014 query_canceled, are about
    the query, and other errors without a SQLSTATE are bugs, such as a missing parameter.
    """
    if not isinstance(error, psycopg.OperationalError):
        return False
    sqlstate = error.sqlstate
    return sqlstate is None or sqlstate.startswith(("08", "57P"))


def error_response(error: BaseException, request_id: str) -> JSONResponse:
    """Nothing of the error but its kind: its text can quote a row of the journal."""
    if is_unavailable(error):
        return JSONResponse(
            {"detail": "unavailable", "request_id": request_id},
            status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
        )
    return JSONResponse(
        {"detail": "internal_error", "request_id": request_id},
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
