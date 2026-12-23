from typing import Literal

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
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-20b"
    agent_mode: Literal["live", "offline"] = "offline"
    input_usd_per_million: float | None = None
    output_usd_per_million: float | None = None
    public_host: str = ""


settings = Settings()
