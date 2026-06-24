"""Portal authentication routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.accounts import AccountConflictError, attach_phone_to_user, claim_or_create_portal_user, find_user_by_email
from app.auth.models import User
from app.auth.security import create_access_token, decode_access_token, hash_password, verify_password
from app.config.settings import get_settings
from app.database.session import SessionLocal
from jose import JWTError


router = APIRouter(tags=["Auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/signin")
settings = get_settings()


class AuthPayload(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)
    phone_number: str | None = None


class UserResponse(BaseModel):
    id: int
    email: str
    name: str
    phone_number: str | None = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class PhoneUpdatePayload(BaseModel):
    phone_number: str = Field(min_length=3)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _user_to_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, name=user.name, phone_number=user.phone_number)


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = decode_access_token(settings.SECRET_KEY, token)
        user_id = int(payload["uid"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    return user


@router.post("/auth/signup", response_model=AuthResponse)
def signup(payload: AuthPayload, db: Session = Depends(get_db)):
    if "@" not in payload.email:
        raise HTTPException(status_code=422, detail="Please provide a valid email address.")
    try:
        user = claim_or_create_portal_user(
            db,
            email=payload.email,
            password=payload.password,
            name=payload.email.split("@", 1)[0],
            phone_number=payload.phone_number,
        )
    except AccountConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    token = create_access_token(settings.SECRET_KEY, subject=user.email, user_id=user.id)
    return AuthResponse(access_token=token, user=_user_to_response(user))


@router.post("/auth/signin", response_model=AuthResponse)
def signin(payload: AuthPayload, db: Session = Depends(get_db)):
    if "@" not in payload.email:
        raise HTTPException(status_code=422, detail="Please provide a valid email address.")
    user = find_user_by_email(db, payload.email.lower())
    if not user or not verify_password(payload.password, user.password_salt, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = create_access_token(settings.SECRET_KEY, subject=user.email, user_id=user.id)
    return AuthResponse(access_token=token, user=_user_to_response(user))


@router.get("/auth/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return _user_to_response(current_user)


@router.patch("/auth/me/phone", response_model=UserResponse)
def update_phone_number(
    payload: PhoneUpdatePayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        user = attach_phone_to_user(db, current_user, payload.phone_number)
    except AccountConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _user_to_response(user)
