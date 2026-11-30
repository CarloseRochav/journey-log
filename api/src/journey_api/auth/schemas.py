from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from journey_api.auth.passwords import PASSWORD_MAX_LENGTH

EMAIL_MAX_LENGTH = 254

# Postgres text cannot hold NUL
NO_NUL = r"^[^\x00]*$"


class Credentials(BaseModel):
    # No other rules: whatever no user can have is simply wrong
    email: Annotated[str, StringConstraints(max_length=EMAIL_MAX_LENGTH, pattern=NO_NUL)]
    password: Annotated[str, StringConstraints(max_length=PASSWORD_MAX_LENGTH, pattern=NO_NUL)]


class UserOut(BaseModel):
    email: str
    timezone: str


class InvalidCredentials(BaseModel):
    detail: Literal["invalid_credentials"]


class NotAuthenticated(BaseModel):
    detail: Literal["not_authenticated"]
