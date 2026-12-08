from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    database_url: str = "postgresql+psycopg2://postgres:postgres@localhost:5432/gyankosh"
    storage_backend: str = "local"
    local_storage_path: str = "./storage_data"
    api_key: str = "dev-local-key"
    # Comma-separated list of allowed frontend origins, e.g.
    # "https://gyankosh-frontend.onrender.com,https://app.example.com".
    # Defaults to the local Vite dev server only.
    cors_allowed_origins: str = "http://localhost:5173"
    # Spend guard on upload + regenerate (see api/rate_limit.py).
    max_llm_requests_per_hour_per_client: int = 10
    max_llm_requests_per_day: int = 50


@lru_cache
def get_settings() -> Settings:
    return Settings()
