"""Authentication and authorization.

* Passwords: Argon2id (argon2-cffi defaults), never stored or logged in plain text.
* Sessions: short-lived signed JWT (HS256) sent as `Authorization: Bearer`. The token carries only the
  user id; the role is re-read from the database on every request so demotions and deactivations take
  effect immediately instead of when the token expires.
* Authorization: `require_roles(...)` dependencies; resource ownership is checked in the services.
"""
import logging
import re
import time
from collections.abc import Callable

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.deps import get_db
from app.errors import AuthError, ForbiddenError, ValidationFailed
from app.models import User

logger = logging.getLogger(__name__)

ROLES = ("user", "agent", "admin")
_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("verity-dummy-password")  # burned on unknown emails to even out login timing
_bearer = HTTPBearer(auto_error=False)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        raise ValidationFailed("Please enter a valid email address.")
    return email


def validate_password(password: str, min_length: int) -> None:
    if len(password) < min_length:
        raise ValidationFailed(f"Password must be at least {min_length} characters.")
    if len(password) > 128:
        raise ValidationFailed("Password must be at most 128 characters.")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


def create_access_token(user_id: str, secret: str, expire_minutes: int) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user_id, "iat": now, "exp": now + expire_minutes * 60}, secret, algorithm="HS256")


def decode_access_token(token: str, secret: str) -> str | None:
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None
    return claims.get("sub")


def current_user(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                 db: Session = Depends(get_db)) -> User:
    if creds is None:
        raise AuthError("Authentication required.")
    user_id = decode_access_token(creds.credentials, request.app.state.container.jwt_secret)
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise AuthError("Your session is invalid or has expired. Please sign in again.")
    return user


def require_roles(*roles: str) -> Callable[..., User]:
    def dependency(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise ForbiddenError("You do not have permission to do this.")
        return user
    return dependency
