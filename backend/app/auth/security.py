"""Password hashing and JWT helpers for portal auth."""

from __future__ import annotations

import hashlib
import hmac
import os
from datetime import UTC, datetime, timedelta

from jose import jwt, JWTError


ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24 * 7


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    if salt is None:
        salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return salt, digest.hex()


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    _, actual_hash = hash_password(password, salt)
    return hmac.compare_digest(actual_hash, expected_hash)


def create_access_token(secret_key: str, subject: str, user_id: int) -> str:
    expires_at = datetime.now(UTC) + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    payload = {
        "sub": subject,
        "uid": user_id,
        "exp": expires_at,
        "iat": datetime.now(UTC),
    }
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM)


def decode_access_token(secret_key: str, token: str) -> dict:
    return jwt.decode(token, secret_key, algorithms=[ALGORITHM])


def token_subject(token: str, secret_key: str) -> tuple[int, str]:
    payload = decode_access_token(secret_key, token)
    return int(payload["uid"]), str(payload["sub"])


def is_token_invalid(secret_key: str, token: str) -> bool:
    try:
        decode_access_token(secret_key, token)
        return False
    except JWTError:
        return True
