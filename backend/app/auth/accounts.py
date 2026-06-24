"""Helpers for resolving and claiming account ownership."""

from __future__ import annotations

import os
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import User
from app.auth.security import hash_password


VOICE_PLACEHOLDER_DOMAIN = "voice.local"


class AccountConflictError(ValueError):
    """Raised when an email or phone number is already owned by another account."""


def normalize_phone_number(phone_number: str) -> str:
    return phone_number.strip()


def _phone_slug(phone_number: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z]+", "", phone_number)
    return slug or "voice"


def _is_voice_placeholder(user: User) -> bool:
    return user.email.endswith(f"@{VOICE_PLACEHOLDER_DOMAIN}")


def find_user_by_email(db: Session, email: str) -> User | None:
    stmt = select(User).where(User.email == email.lower())
    return db.execute(stmt).scalars().first()


def find_user_by_phone(db: Session, phone_number: str) -> User | None:
    stmt = select(User).where(User.phone_number == normalize_phone_number(phone_number))
    return db.execute(stmt).scalars().first()


def resolve_user_for_phone(db: Session, phone_number: str) -> User:
    """Return the existing owner for a phone number or create a placeholder account."""
    normalized_phone = normalize_phone_number(phone_number)
    existing = find_user_by_phone(db, normalized_phone)
    if existing:
        return existing

    placeholder_password = os.urandom(32).hex()
    salt, password_hash = hash_password(placeholder_password)
    suffix = normalized_phone[-4:] if len(normalized_phone) >= 4 else _phone_slug(normalized_phone)
    user = User(
        email=f"voice_{_phone_slug(normalized_phone)}@{VOICE_PLACEHOLDER_DOMAIN}",
        name=f"Voice {suffix}",
        phone_number=normalized_phone,
        password_salt=salt,
        password_hash=password_hash,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def claim_or_create_portal_user(
    db: Session,
    *,
    email: str,
    password: str,
    name: str,
    phone_number: str | None = None,
) -> User:
    """Create a new user, rejecting any phone number already present in the system."""
    normalized_email = email.lower()
    existing_email = find_user_by_email(db, normalized_email)
    if existing_email:
        raise AccountConflictError("An account with this email already exists.")

    normalized_phone = normalize_phone_number(phone_number) if phone_number else None
    if normalized_phone:
        existing_phone = find_user_by_phone(db, normalized_phone)
        if existing_phone:
            raise AccountConflictError("An account with this phone number already exists.")

    salt, password_hash = hash_password(password)
    user = User(
        email=normalized_email,
        name=name,
        phone_number=normalized_phone,
        password_salt=salt,
        password_hash=password_hash,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def attach_phone_to_user(db: Session, user: User, phone_number: str) -> User:
    """Attach a phone number to an existing user if it is not already owned."""
    normalized_phone = normalize_phone_number(phone_number)
    existing_phone = find_user_by_phone(db, normalized_phone)
    if existing_phone and existing_phone.id != user.id:
        raise AccountConflictError("An account with this phone number already exists.")

    user.phone_number = normalized_phone
    db.commit()
    db.refresh(user)
    return user
