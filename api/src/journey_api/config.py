from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed settings, read from JOURNEY_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="JOURNEY_")

    database_url: SecretStr
    # Off only for http://localhost
    cookie_secure: bool = True


def load_settings() -> Settings:
    # Not Settings(): Pyright wants the required fields as arguments
    return Settings.model_validate({})


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_settings)]


class OwnerSettings(BaseSettings):
    """For commands that run as journey_owner. The API never has this URL."""

    model_config = SettingsConfigDict(env_prefix="JOURNEY_")

    migration_database_url: SecretStr


def load_owner_settings() -> OwnerSettings:
    return OwnerSettings.model_validate({})
