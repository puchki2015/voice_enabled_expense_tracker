"""ORM models for voice calls and expenses."""

from datetime import UTC, datetime, date
from decimal import Decimal
import json

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def utc_now() -> datetime:
    # Store naive UTC timestamps so local SQLite and production Postgres behave
    # consistently without extra timezone handling in the model layer.
    return datetime.now(UTC).replace(tzinfo=None)


class CallLog(Base):
    # Tracks one call session, its transcript state, and parser/confirmation
    # metadata so the voice flow can resume after each user turn.
    __tablename__ = "voice_call_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, nullable=True)
    provider_call_id: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    caller_number: Mapped[str] = mapped_column(String(40), index=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    parsed_intent: Mapped[str | None] = mapped_column(String(40), nullable=True)
    parser_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    parsed_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="STARTED")
    pending_action: Mapped[str | None] = mapped_column(String(40), nullable=True)
    pending_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

    expenses = relationship("Expense", back_populates="call")
    user = relationship("User")

    def set_payload(self, payload: dict | None) -> None:
        # Store structured parser output as JSON text for later reuse.
        self.parsed_payload = json.dumps(payload, default=str) if payload is not None else None

    def set_pending_payload(self, payload: dict | None) -> None:
        # Mirror the command that is waiting for user confirmation.
        self.pending_payload = json.dumps(payload, default=str) if payload is not None else None


class Expense(Base):
    # Stores the actual expense records that the portal and summary endpoints
    # read from.
    __tablename__ = "voice_expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    category: Mapped[str] = mapped_column(String(100), index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(20), default="call")
    call_id: Mapped[int | None] = mapped_column(ForeignKey("voice_call_logs.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    call = relationship("CallLog", back_populates="expenses")
    user = relationship("User")
