import os
from typing import Literal

from dotenv import dotenv_values
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: SecretStr
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(1440, gt=0)
    confirmation_ttl_seconds: int = Field(300, gt=0)
    simulator_step_seconds: int = Field(30, gt=0)
    simulator_enabled: bool = True
    app_env: str = "local"
    mcp_server_url: str = "http://127.0.0.1:8000/mcp"
    xkiro_api_key: SecretStr | None = None
    xkiro_model: str = "qwen/qwen3.8-max:free"
    xkiro_min_interval_seconds: float = Field(1.0, ge=0, le=60)
    agent_mode: Literal["live", "offline"] = "offline"
    input_usd_per_million: float | None = None
    output_usd_per_million: float | None = None
    public_host: str = ""


def load_settings() -> Settings:
    # A developer can rotate the local key without changing the machine-wide key.
    # Keep normal environment precedence for deployments and all other settings.
    local = dotenv_values(".env")
    environment = os.getenv("APP_ENV", local.get("APP_ENV", "local"))
    # Render injects the assigned hostname, including any uniqueness suffix.
    render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "")
    if environment == "production" and render_host.endswith(".onrender.com"):
        host = os.getenv("PUBLIC_HOST", "")
        if not host or host.endswith(".onrender.com"):
            return Settings(public_host=render_host)
    if environment == "local" and local.get("XKIRO_API_KEY"):
        return Settings(xkiro_api_key=SecretStr(local["XKIRO_API_KEY"]))
    return Settings()


settings = load_settings()
