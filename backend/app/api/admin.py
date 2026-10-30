from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics import compute_stats
from app.deps import get_db
from app.errors import ConflictError, NotFoundError
from app.models import User
from app.schemas import UserOut, UserPatch
from app.security import require_roles

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats")
def stats(_: User = Depends(require_roles("admin")), db: Session = Depends(get_db)) -> dict:
    return compute_stats(db)


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(require_roles("admin")), db: Session = Depends(get_db)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at.desc()).limit(500)))


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserPatch, me: User = Depends(require_roles("admin")), db: Session = Depends(get_db)) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found.")
    if user.id == me.id and ((body.role and body.role != "admin") or body.is_active is False):
        raise ConflictError("You cannot demote or deactivate your own account.")  # avoids locking the last admin out
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    db.commit()
    return user
