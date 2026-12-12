from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints

from journey_api.auth.passwords import PASSWORD_MAX_LENGTH
from journey_api.schemas import NO_NUL

EMAIL_MAX_LENGTH = 254


class Credentials(BaseModel):
    # No other rules: whatever no user can have is simply wrong
    email: Annotated[str, StringConstraints(max_length=EMAIL_MAX_LENGTH, pattern=NO_NUL)]
    password: Annotated[str, StringConstraints(max_length=PASSWORD_MAX_LENGTH, pattern=NO_NUL)]


class UserOut(BaseModel):
    # First: acceptance.sh reads the first field as the id. The web app keys drafts by it
    id: UUID
    email: str
    timezone: str


class InvalidCredentials(BaseModel):
    detail: Literal["invalid_credentials"]


class Unavailable(BaseModel):
    detail: Literal["unavailable"]


class NotAuthenticated(BaseModel):
    detail: Literal["not_authenticated"]


# How a router that depends on current_user declares its 401
NOT_AUTHENTICATED: dict[str, Any] = {
    "model": NotAuthenticated,
    "description": "There is no session, or it has ended",
}
