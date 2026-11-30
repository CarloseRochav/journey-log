"""What the schemas of several packages share."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# Postgres text cannot hold NUL; Pydantic rejects lone surrogates itself
NO_NUL = r"^[^\x00]*$"

# Strict: neither "1" nor true is a number
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class RequestModel(BaseModel):
    """Refuses unknown fields, so a misspelled one is not silently dropped."""

    model_config = ConfigDict(extra="forbid")


class NotFound(BaseModel):
    detail: Literal["not_found"]


class InvalidField(BaseModel):
    type: str
    loc: list[str | int]
    msg: str


# What main.validation_error sends
class InvalidRequest(BaseModel):
    detail: list[InvalidField]
