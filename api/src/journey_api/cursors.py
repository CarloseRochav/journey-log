"""The opaque cursors of the lists that are read page by page."""

import base64
import binascii
import json

from fastapi.exceptions import RequestValidationError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError


def encode_cursor(cursor: BaseModel) -> str:
    """Opaque to the client: base64url JSON of the last row's sort key."""
    return base64.urlsafe_b64encode(cursor.model_dump_json().encode()).decode().rstrip("=")


def decode_cursor[Cursor: BaseModel](value: str | None, model: type[Cursor]) -> Jsonb | None:
    """The cursor as the function's jsonb, or a 422 like any invalid query parameter."""
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        cursor = model.model_validate(json.loads(raw))
    except (binascii.Error, ValueError, ValidationError):
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("query", "cursor"), "msg": "Invalid cursor"}]
        ) from None
    return Jsonb(cursor.model_dump(mode="json"))
