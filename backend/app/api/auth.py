from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.container import Container
from app.deps import get_container, get_db
from app.errors import AuthError, ConflictError, ForbiddenError
from app.models import User
from app.schemas import Credentials, TokenOut, UserOut
from app.security import (burn_password_check, create_access_token, current_user, hash_password, normalize_email,
                          validate_password, verify_password)

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_for(user: User, c: Container) -> TokenOut:
    return TokenOut(access_token=create_access_token(user.id, c.jwt_secret, c.settings.jwt_expire_minutes),
                    user=UserOut.model_validate(user))


@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: Credentials, c: Container = Depends(get_container), db: Session = Depends(get_db)) -> TokenOut:
    if not c.settings.allow_registration:
        raise ForbiddenError("Registration is disabled on this server.")
    email = normalize_email(body.email)
    validate_password(body.password, c.settings.min_password_length)
    if db.scalar(select(User).where(User.email == email)):
        raise ConflictError("An account with this email already exists.")
    user = User(email=email, password_hash=hash_password(body.password), role="user")  # self-service is always 'user'
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two simultaneous registrations for the same email
        db.rollback()
        raise ConflictError("An account with this email already exists.")
    return _token_for(user, c)


@router.post("/login", response_model=TokenOut)
def login(body: Credentials, c: Container = Depends(get_container), db: Session = Depends(get_db)) -> TokenOut:
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None:
        burn_password_check(body.password)  # similar timing whether or not the email exists
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise AuthError("Invalid email or password.")  # one message for every failure: no account enumeration
    return _token_for(user, c)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> User:
    return user
