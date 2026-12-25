"""Authentication primitives shared by REST and the future MCP server."""
import hashlib
import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import ApiToken, Cart, Restaurant, User

AUTH_TOKEN_TTL_SECONDS = int(os.getenv("AUTH_TOKEN_TTL_SECONDS", "86400"))
if AUTH_TOKEN_TTL_SECONDS <= 0:
    raise ValueError("AUTH_TOKEN_TTL_SECONDS must be positive")

password_hasher = PasswordHash.recommended()
bearer_scheme = HTTPBearer(auto_error=False)
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")

@dataclass(frozen=True)
class AuthPrincipal:
    user: User
    token: ApiToken

def utc_now() -> datetime:
    return datetime.now(UTC)

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def hash_password(password: str) -> str:
    return password_hasher.hash(password)

@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    # Match the cost of an unsuccessful real password check for unknown accounts.
    return hash_password(secrets.token_urlsafe(32))

def verify_password(password: str, stored_hash: str | None) -> bool:
    valid = password_hasher.verify(password, stored_hash or _dummy_hash())
    return bool(stored_hash and valid)

def issue_token(db: Session, user: User) -> tuple[str, datetime]:
    """Add token to the current transaction. The caller owns commit/rollback."""
    raw_token = secrets.token_urlsafe(32)
    expires_at = utc_now() + timedelta(seconds=AUTH_TOKEN_TTL_SECONDS)
    db.add(ApiToken(
        token_hash=hash_token(raw_token),
        user_id=user.id,
        expires_at=expires_at,
    ))
    return raw_token, expires_at

def resolve_token(db: Session, raw_token: str) -> AuthPrincipal | None:
    """Future MCP middleware can call this exact function, with its own DB session."""
    if not isinstance(raw_token, str) or not TOKEN_PATTERN.fullmatch(raw_token):
        return None
    row = db.execute(
        select(User, ApiToken)
        .join(ApiToken, ApiToken.user_id == User.id)
        .where(
            ApiToken.token_hash == hash_token(raw_token),
            ApiToken.revoked_at.is_(None),
            ApiToken.expires_at > utc_now(),
        )
    ).one_or_none()
    if row is None:
        return None
    user, token = row
    return AuthPrincipal(user=user, token=token)

def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid, missing, expired or revoked bearer token",
        headers={"WWW-Authenticate": "Bearer"},
    )

def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    principal = resolve_token(db, credentials.credentials)
    if principal is None:
        raise unauthorized()
    return principal

def get_current_user(principal: AuthPrincipal = Depends(get_current_principal)) -> User:
    return principal.user

def city_coordinates(db: Session, city: str) -> tuple[float, float]:
    """Deterministic approximation for the dataset's six supported cities."""
    lat, lng = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng))
        .where(Restaurant.city == city)
    ).one()
    if lat is None or lng is None:
        raise HTTPException(503, "City catalogue is unavailable; seed the database first")
    return float(lat), float(lng)

def create_user_and_cart(db: Session, **fields) -> User:
    user = User(**fields)
    db.add(user)
    db.flush()  # Allocate the UUID before creating dependent rows.
    db.add(Cart(user_id=user.id, constraints={}, version=0))
    return user

def lock_user(db: Session, user_id: str) -> User:
    """All later cart/checkout mutations should acquire the User lock before Cart."""
    user = db.scalar(
        select(User).where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise unauthorized()
    return user
