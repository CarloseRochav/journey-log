import os
from typing import Annotated, Self

from fastapi import Depends, Request
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The keys of Compose and the tests start with it
DEV_KEY_PREFIX = "dev-only-"
MIN_KEY_BYTES = 32


class Settings(BaseSettings):
    """Typed settings, read from JOURNEY_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="JOURNEY_")

    database_url: SecretStr
    # Off only for http://localhost
    cookie_secure: bool = True
    # Without X-Client-IP, a login is refused (503) when this is on, and is not limited per
    # address when it is off. Off only where nginx is not in front: Compose's api, the tests
    require_client_ip: bool = True
    # Of the HMAC that keys login_ip_attempts. Never a default: Compose and the tests set a
    # dev-only- key, which Container Apps refuses
    login_ip_key: SecretStr

    @model_validator(mode="after")
    def _check_login_ip_key(self) -> Self:
        key = self.login_ip_key.get_secret_value()
        if len(key.encode()) < MIN_KEY_BYTES:
            raise ValueError(f"JOURNEY_LOGIN_IP_KEY: at least {MIN_KEY_BYTES} bytes")
        # Set by Container Apps in every container it runs
        if key.startswith(DEV_KEY_PREFIX) and os.environ.get("CONTAINER_APP_NAME"):
            raise ValueError("JOURNEY_LOGIN_IP_KEY: a dev-only key in Container Apps")
        return self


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
