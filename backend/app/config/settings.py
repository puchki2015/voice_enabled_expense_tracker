"""Central settings for the backend runtime.

Keeping configuration in one place makes the rest of the app simpler and keeps
environment parsing out of business logic.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class Settings(BaseSettings):
    # Pydantic reads .env and environment variables into typed settings.
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore"
    )

    APP_NAME: str = "Voice Expense Tracker"

    OPENAI_API_KEY: str

    DATABASE_URL: str

    LLM_PARSER_ENABLED: bool = True
    LLM_PARSER_MODEL: str = "gpt-4o-mini"
    LLM_PARSER_CONFIDENCE_THRESHOLD: float = 0.7
    LLM_PARSER_MIN_CONFIDENCE: float = 0.5
    TWILIO_SPEECH_CONFIDENCE_THRESHOLD: float = 0.85
    TWILIO_CLARIFICATION_MAX_TURNS: int = 3

    SECRET_KEY: str = "dev-secret-key"

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"


@lru_cache
def get_settings():
    # Cache settings once per process so imports do not repeatedly re-read env.
    return Settings()
