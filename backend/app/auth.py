import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field

from . import config as app_config
from .config import (
    ADMIN_EMAIL, ADMIN_NAME, ADMIN_PASSWORD,
    JWT_EXPIRE_HOURS, JWT_SECRET,
)
from .db import users

# Keep a hard fallback so admin sessions still work if config is partially edited.
ADMIN_USER_ID = getattr(app_config, "ADMIN_USER_ID", "env-admin") or "env-admin"

bearer_scheme = HTTPBearer(auto_error=False)


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    role: Literal["user", "admin"] = "user"


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    new_password: str = Field(min_length=6, max_length=128)


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(email: str, otp: str) -> str:
    return hmac.new(JWT_SECRET.encode("utf-8"), f"{email}:{otp}".encode("utf-8"), hashlib.sha256).hexdigest()


def otp_matches(email: str, otp: str, otp_hash: str) -> bool:
    return hmac.compare_digest(hash_otp(email, otp), otp_hash or "")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def admin_configured() -> bool:
    return bool(ADMIN_EMAIL and ADMIN_PASSWORD)


def _secure_equal(left: str, right: str) -> bool:
    """Constant-time compare that never raises on length mismatch."""
    try:
        return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
    except Exception:
        return False


def verify_admin_credentials(email: str, password: str) -> bool:
    if not admin_configured():
        return False
    return _secure_equal(email.strip().lower(), ADMIN_EMAIL) and _secure_equal(password, ADMIN_PASSWORD)


def admin_user_doc() -> dict:
    return {
        "_id": ADMIN_USER_ID,
        "name": ADMIN_NAME,
        "email": ADMIN_EMAIL,
        "role": "admin",
        "created_at": None,
    }


def create_access_token(user_id: str, email: str, role: str = "user") -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRE_HOURS),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.")


def is_admin(doc: dict) -> bool:
    if not doc:
        return False
    if doc.get("role") == "admin":
        return True
    if str(doc.get("_id", "")) == ADMIN_USER_ID:
        return True
    email = (doc.get("email") or "").lower()
    return bool(ADMIN_EMAIL and email == ADMIN_EMAIL and doc.get("role") == "admin")


def serialize_user(doc: dict) -> dict:
    return {
        "id": str(doc.get("_id", "")),
        "name": doc.get("name", ""),
        "email": doc.get("email", ""),
        "role": "admin" if is_admin(doc) else "user",
        "is_admin": is_admin(doc),
        "created_at": doc.get("created_at").isoformat() if hasattr(doc.get("created_at"), "isoformat") else doc.get("created_at"),
    }


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    payload = decode_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.")

    token_email = (payload.get("email") or "").lower()
    token_role = payload.get("role")
    # Env-admin sessions are never loaded from MongoDB.
    if admin_configured() and (
        user_id in (ADMIN_USER_ID, "admin", "env-admin")
        or (token_role == "admin" and token_email == ADMIN_EMAIL)
    ):
        return admin_user_doc()

    user = users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")
    issued_at = payload.get("iat")
    changed_at = user.get("password_changed_at")
    if issued_at and changed_at:
        if changed_at.tzinfo is None:
            changed_at = changed_at.replace(tzinfo=timezone.utc)
        if int(issued_at) < int(changed_at.timestamp()):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password was changed. Please sign in again.")
    return user


def get_admin_user(user: dict = Depends(get_current_user)) -> dict:
    if not is_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required.")
    return user
