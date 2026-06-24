"""FastAPI application entrypoint for the voice expense backend.

This module bootstraps the API, validates the database on startup, applies
minimal schema repair for older local SQLite files, and mounts the route set.
"""

from contextlib import asynccontextmanager
import logging
from sqlalchemy import text
from sqlalchemy import inspect as sa_inspect

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.voice_expenses import router as voice_expenses_router
from app.auth.models import User
from app.logging_config import configure_logging
from app.voice.models import CallLog, Expense

from app.database.base import Base
from app.database.session import engine
from app.config.settings import get_settings


configure_logging()
logger = logging.getLogger(__name__)
settings = get_settings()


def _ensure_voice_schema():
    # SQLite does not automatically migrate existing tables, so this helper
    # patches older local databases that were created before provider_call_id
    # or user ownership columns were added to the voice tables.
    inspector = sa_inspect(engine)
    if "voice_call_logs" not in inspector.get_table_names():
        return

    columns = {col["name"] for col in inspector.get_columns("voice_call_logs")}
    if "user_id" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE voice_call_logs ADD COLUMN user_id INTEGER"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_voice_call_logs_user_id ON voice_call_logs (user_id)"))
    if "provider_call_id" in columns:
        return

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE voice_call_logs ADD COLUMN provider_call_id VARCHAR(64)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_voice_call_logs_provider_call_id ON voice_call_logs (provider_call_id)"))


def _ensure_call_parser_source_column():
    inspector = sa_inspect(engine)
    if "voice_call_logs" not in inspector.get_table_names():
        return

    columns = {col["name"] for col in inspector.get_columns("voice_call_logs")}
    if "parser_source" in columns:
        return

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE voice_call_logs ADD COLUMN parser_source VARCHAR(20)"))


def _ensure_expense_user_column():
    inspector = sa_inspect(engine)
    if "voice_expenses" not in inspector.get_table_names():
        return

    columns = {col["name"] for col in inspector.get_columns("voice_expenses")}
    if "user_id" in columns:
        return

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE voice_expenses ADD COLUMN user_id INTEGER"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_voice_expenses_user_id ON voice_expenses (user_id)"))


def _ensure_user_phone_column():
    inspector = sa_inspect(engine)
    if "users" not in inspector.get_table_names():
        return

    columns = {col["name"] for col in inspector.get_columns("users")}
    if "phone_number" in columns:
        return

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE users ADD COLUMN phone_number VARCHAR(40)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_phone_number ON users (phone_number)"))


def _configure_cors(app: FastAPI):
    origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup is intentionally strict:
    # 1. confirm DB access
    # 2. create missing tables
    # 3. repair the legacy call log schema if needed
    logger.info(f"Starting voice expense backend database_url={engine.url}")

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        logger.info("Database connection successful")
        Base.metadata.create_all(bind=engine)
        _ensure_user_phone_column()
        _ensure_voice_schema()
        _ensure_call_parser_source_column()
        _ensure_expense_user_column()
        logger.info("Database schema initialized")
    except Exception as ex:
        logger.exception("Startup failed")
        raise

    yield

    logger.info("Shutting down voice expense backend")


app = FastAPI(
    title="Voice Expense Tracker",
    lifespan=lifespan
)
_configure_cors(app)


# Lightweight health endpoint for tests, deployments, and manual checks.
@app.get("/health")
async def root_health():
    return {"status": "healthy"}

# Versioned API prefix keeps the route surface stable for the frontend and
# Twilio webhooks.
app.include_router(
    auth_router,
    prefix="/api/v1"
)

app.include_router(
    voice_expenses_router,
    prefix="/api/v1"
)
