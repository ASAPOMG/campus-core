from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import User
from app.core.security import verify_password


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email.lower().strip()))
    if user is None or not user.is_active:
        return None

    if not verify_password(password, user.hashed_password):
        return None

    return user
