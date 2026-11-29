from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed settings, read from JOURNEY_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="JOURNEY_")

    database_url: SecretStr


def load_settings() -> Settings:
    # Not Settings(): Pyright wants the required fields as arguments
    return Settings.model_validate({})
