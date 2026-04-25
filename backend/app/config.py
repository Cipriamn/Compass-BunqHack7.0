"""Runtime configuration loaded from env / .env.

The app must run locally with zero bunq credentials (mock adapter kicks in),
so every bunq-related field is optional. Agent provider defaults to the
rule-based extractor so demos don't require LLM keys either.
"""

from __future__ import annotations

from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentProvider(str, Enum):
    RULES = "rules"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"


class BunqEnvironment(str, Enum):
    SANDBOX = "SANDBOX"
    PRODUCTION = "PRODUCTION"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- app ------------------------------------------------------------
    app_name: str = "bunq Trip Planner"
    database_url: str = "sqlite:///./trip_planner.db"
    upload_dir: Path = Path("./uploads")
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # --- bunq -----------------------------------------------------------
    bunq_api_key: SecretStr = Field(default=SecretStr(""))
    bunq_device_description: str = "trip-planner-dev"
    bunq_environment: BunqEnvironment = BunqEnvironment.SANDBOX
    bunq_context_file: Path = Path("./.bunq_sandbox_context.conf")

    # Startup hook that auto-provisions a bunq Sandbox user when the
    # existing BUNQ_API_KEY is empty or no longer works. Sandbox-only —
    # never runs against production. Disable in tests or when you want
    # to control credentials manually.
    bunq_auto_provision_sandbox: bool = True

    # --- agent ----------------------------------------------------------
    agent_provider: AgentProvider = AgentProvider.RULES
    anthropic_api_key: SecretStr = Field(default=SecretStr(""))
    openai_api_key: SecretStr = Field(default=SecretStr(""))
    brave_search_api_key: SecretStr = Field(default=SecretStr(""))

    # --- demo knobs -----------------------------------------------------
    default_currency: str = "EUR"
    mock_home_city: str = "Amsterdam"
    mock_detected_city: str = "Barcelona"

    # --- convenience ----------------------------------------------------
    def bunq_api_key_value(self) -> str:
        return self.bunq_api_key.get_secret_value()

    def anthropic_api_key_value(self) -> str:
        return self.anthropic_api_key.get_secret_value()

    def openai_api_key_value(self) -> str:
        return self.openai_api_key.get_secret_value()

    def brave_search_api_key_value(self) -> str:
        return self.brave_search_api_key.get_secret_value()

    def has_bunq_credentials(self) -> bool:
        return bool(self.bunq_api_key_value())

    def has_anthropic_credentials(self) -> bool:
        return bool(self.anthropic_api_key_value())

    def has_brave_search_credentials(self) -> bool:
        return bool(self.brave_search_api_key_value())

    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
