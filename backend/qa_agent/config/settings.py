"""Central settings. Values come from environment variables or a .env file.

Rule from the design docs: secrets are never hard-coded and never logged.
Every variable is prefixed ``QA_`` (for example ``QA_API_TOKENS``).
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from qa_agent.models.enums import UserRole


class ApiToken(BaseModel):
    name: str
    role: UserRole


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="QA_", extra="ignore")

    app_name: str = "QA Testing Agent"

    # Default and maximum hard budgets per run (TR: hard cap, stop when reached)
    default_token_budget: int = 200_000
    default_tool_call_budget: int = 200
    max_token_budget: int = 1_000_000
    max_tool_call_budget: int = 1_000

    # Where the database, checkpoints, evidence and reports live.
    data_dir: Path = Path("data")
    database_url: str | None = None  # default: SQLite file inside data_dir

    # API access. A JSON object: {"<secret token>": {"name": "...", "role": "qa_lead"}}.
    # Empty by default: with no tokens configured nobody can call the API (fail closed).
    api_tokens: dict[str, ApiToken] = {}

    # Model access. No key -> the API still starts, but creating a run returns 503.
    llm_provider: Literal["auto", "groq", "anthropic", "none"] = "auto"
    groq_api_key: SecretStr | None = None
    groq_strong_model: str = "openai/gpt-oss-120b"  # planner, analyst, writer, reviewer
    groq_fast_model: str = "openai/gpt-oss-20b"  # testers
    anthropic_api_key: SecretStr | None = None
    strong_model: str = "claude-opus-5-5"  # planner, analyst, writer, reviewer
    fast_model: str = "claude-sonnet-5-5"  # testers
    llm_timeout_s: float = 120.0

    worker_threads: int = 4
    # Light mode skips images, video and fonts in the test browser (saves memory and time).
    # Turn it off to see pages fully drawn in the live screenshots.
    browser_light: bool = True
    tool_timeout_s: float = 30.0
    rate_limit_interval_s: float = 0.2  # minimum gap between calls to one host

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'qa_agent.db').as_posix()}"


settings = Settings()
