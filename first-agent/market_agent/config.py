from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    agent_name: str = "Market Agent"
    workspace_root: str = "/Users/auser/Projects/ml-agent"
    backend_path: str = "/Users/auser/Projects/ml-agent/backend"
    backend_python_path: str = "/Users/auser/Projects/ml-agent/backend/venv/bin/python"
    feedback_store_path: str = "/Users/auser/Projects/ml-agent/first-agent/.market_agent_feedback.json"
    last_generation_path: str = "/Users/auser/Projects/ml-agent/first-agent/.market_agent_last_run.json"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
