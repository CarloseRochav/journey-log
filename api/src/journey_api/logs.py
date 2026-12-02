"""JSON log lines that never carry an exception's text.

uvicorn loads log_config.json, which uses JsonFormatter, so its own lines look the same.
"""

import json
import logging
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

# Set by the request middleware for the duration of a request
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# The only attributes of a record that become fields; an `extra` of another name is dropped
EXTRA_FIELDS = ("event", "method", "route", "status", "duration_ms", "user_id")

# Enough for a chain of causes, and a stop for a cycle
_MAX_CAUSES = 5


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": _message(record),
        }
        request_id = request_id_var.get()
        if request_id is not None:
            line["request_id"] = request_id
        for field in EXTRA_FIELDS:
            if field in record.__dict__:
                line[field] = record.__dict__[field]
        if record.exc_info and record.exc_info[1] is not None:
            line["exception"] = describe_exception(record.exc_info[1])
        return json.dumps(line, default=str, ensure_ascii=False)


def describe_exception(error: BaseException, depth: int = 0) -> dict[str, Any]:
    """Type, SQLSTATE and frames. The message and a psycopg error's DETAIL can quote data."""
    description: dict[str, Any] = {
        "type": _type_name(error),
        "sqlstate": getattr(error, "sqlstate", None),
        "frames": [
            {"file": frame.filename, "line": frame.lineno, "function": frame.name}
            for frame in traceback.extract_tb(error.__traceback__)
        ],
    }
    cause = error.__cause__
    if cause is None and not error.__suppress_context__:
        cause = error.__context__
    if cause is not None and depth < _MAX_CAUSES:
        description["cause"] = describe_exception(cause, depth + 1)
    return description


# What traceback.format_exc() starts with; uvicorn logs a failed lifespan's text like this
_TRACEBACK = "Traceback (most recent call last):"


def _message(record: logging.LogRecord) -> str:
    """The message, with each exception in it or among its arguments reduced to its type."""
    if isinstance(record.msg, BaseException):
        return _type_name(record.msg)
    message = str(record.msg)
    if _TRACEBACK in message:
        # Formatted before it was logged, so the exception's text is in it
        return "traceback_omitted"
    if not record.args:
        return message
    args = record.args
    try:
        if isinstance(args, tuple):
            formatted = message % tuple(_mask(arg) for arg in args)
            return "traceback_omitted" if _TRACEBACK in formatted else formatted
        formatted = message % {key: _mask(value) for key, value in args.items()}
    except (TypeError, ValueError, KeyError):
        # A broken format string: the template alone, never the arguments
        return message
    return "traceback_omitted" if _TRACEBACK in formatted else formatted


def _mask(value: object) -> object:
    return _type_name(value) if isinstance(value, BaseException) else value


def _type_name(error: BaseException) -> str:
    cls = type(error)
    return f"{cls.__module__}.{cls.__qualname__}"
