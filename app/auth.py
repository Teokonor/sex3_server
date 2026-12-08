from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuthToken, User


def username_error(username: str) -> str:
    value = username.strip()
    if len(value) < 1 or len(value) > 20:
        return "Никнейм должен содержать от 1 до 20 символов."
    if any(ord(char) < 32 for char in value):
        return "Никнейм содержит недопустимые символы."
    forbidden = ",~/'\"\\:<>|?*"
    if any(char in forbidden for char in value):
        return "Никнейм содержит недопустимые символы."
    return ""


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.scalar(select(User).where(User.username == username.strip()))


def get_user_by_token(db: Session, token: str) -> User | None:
    if not token:
        return None
    record = db.scalar(select(AuthToken).where(AuthToken.token == token))
    if record is None:
        return None
    return db.get(User, record.user_id)


def create_user(db: Session, username: str, password: str) -> User:
    user = User(username=username.strip(), password=password)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def verify_password(user: User, password: str) -> bool:
    # Намеренно простой режим для альфы: пароль хранится и сравнивается как есть.
    return user.password == password


def issue_token(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthToken(token=token, user_id=user.id))
    db.commit()
    return token


def revoke_token(db: Session, token: str) -> None:
    record = db.scalar(select(AuthToken).where(AuthToken.token == token))
    if record is not None:
        db.delete(record)
        db.commit()


def elo_delta(rating: int, opponent_rating: int, score: float, k_factor: int = 32) -> int:
    expected = 1.0 / (1.0 + 10.0 ** ((opponent_rating - rating) / 400.0))
    return round(k_factor * (score - expected))
