"""Application settings, loaded from environment variables / a local .env file.

Secrets are wrapped in ``SecretStr`` so they never show up in logs or reprs.
"""
from __future__ import annotations

from functools import lru_cache
from typing import List, Literal, Optional

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(RuntimeError):
    """Raised when a required setting (for example an API key) is missing."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Adzuna jobs API
    adzuna_app_id: str = ""
    adzuna_app_key: SecretStr = SecretStr("")
    adzuna_results_per_page: int = 50
    adzuna_request_delay_seconds: float = 0.5  # polite gap between pages
    adzuna_max_retries: int = 3
    http_timeout_seconds: float = 20.0

    # LLM
    llm_provider: Literal["gemini", "ollama"] = "gemini"
    google_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-flash-latest"
    ollama_model: str = "qwen3:4b"
    ollama_base_url: str = "http://localhost:11434"
    ollama_num_ctx: int = 8192

    # Local model used automatically when the primary (Gemini) fails or is out of quota.
    # Set LLM_FALLBACK_PROVIDER=none to disable.
    llm_fallback_provider: Optional[Literal["ollama", "none"]] = "ollama"
    llm_retries: int = 2
    llm_retry_delay_seconds: float = 3.0

    # Agent behaviour
    default_country: str = "in"  # only used if the planner LLM is unavailable
    min_relevant_postings: int = 25  # below this the search is "not enough"
    max_search_retries: int = 2  # assessment: at most two broadening retries
    max_clarification_rounds: int = 2
    require_plan_approval: bool = True  # second human-in-the-loop pause
    max_tool_calls: int = 6  # hard cap on search_jobs calls per fetch round

    llm_batch_analysis: bool = True  # Step 4: LLM skill extraction
    llm_batch_size: int = 30  # postings per LLM call (fits the local model's context)

    # Persistence
    checkpoint_db_path: str = "data/checkpoints.sqlite"

    # Long-term memory (LangGraph Store): remembers currency / work mode / experience level across runs
    long_term_memory: bool = True
    memory_db_path: str = "data/memory.sqlite"

    # Web server. Local default is loopback only. For a public deployment set WEB_HOST=0.0.0.0,
    # ALLOWED_HOSTS to your domain(s) and ACCESS_TOKEN (the server refuses to start without one).
    web_host: str = "127.0.0.1"
    port: int = 8000  # read from the PORT variable that most hosting platforms provide
    allowed_hosts: str = "127.0.0.1,localhost"  # comma separated; "*.onrender.com" style wildcards work
    access_token: SecretStr = SecretStr("")  # when set, every page and API call needs it (HTTP Basic password)

    # Logging
    log_level: str = "INFO"

    @property
    def allowed_host_list(self) -> List[str]:
        hosts = [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]
        return hosts or ["127.0.0.1", "localhost"]

    def config_problems(self) -> List[str]:
        """Human-readable list of missing settings (empty list = ready to run).

        Checked once at startup so the user gets one clear message instead of a
        stack trace halfway through a run. No network calls are made here.
        """
        problems: List[str] = []
        if not self.adzuna_app_id or not self.adzuna_app_key.get_secret_value():
            problems.append("ADZUNA_APP_ID and ADZUNA_APP_KEY are not set in .env.")
        if self.llm_provider == "gemini" and not self.google_api_key.get_secret_value():
            problems.append("GOOGLE_API_KEY is not set in .env (LLM_PROVIDER=gemini).")
        return problems

    def require_adzuna(self) -> None:
        if not self.adzuna_app_id or not self.adzuna_app_key.get_secret_value():
            raise ConfigError(
                "ADZUNA_APP_ID and ADZUNA_APP_KEY must be set in your .env file."
            )

    def require_gemini(self) -> None:
        if not self.google_api_key.get_secret_value():
            raise ConfigError("GOOGLE_API_KEY must be set in your .env file.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached settings object."""
    return Settings()
