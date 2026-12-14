from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import (
    create_user,
    get_user_by_token,
    get_user_by_username,
    issue_token,
    revoke_token,
    username_error,
    verify_password,
)
from .db import get_db
from .models import User
from .version import SERVER_VERSION

router = APIRouter()


class AuthCredentials(BaseModel):
    username: str
    password: str


def auth_user(db: Session, authorization: str | None) -> User | None:
    if not authorization:
        return None
    token = authorization.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return get_user_by_token(db, token)


def _user_payload(user: User) -> dict:
    return {"id": user.id, "username": user.username, "rating": user.rating}


@router.post("/auth/register")
def auth_register(payload: AuthCredentials, db: Session = Depends(get_db)) -> dict:
    username = payload.username.strip()
    error = username_error(username)
    if error:
        raise HTTPException(status_code=400, detail=error)
    if not payload.password:
        raise HTTPException(status_code=400, detail="Пароль не может быть пустым.")
    if len(payload.password) > 128:
        raise HTTPException(status_code=400, detail="Пароль слишком длинный.")
    if get_user_by_username(db, username) is not None:
        raise HTTPException(status_code=409, detail="Этот никнейм уже занят.")
    try:
        user = create_user(db, username, payload.password)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Этот никнейм уже занят.")
    token = issue_token(db, user)
    return {
        "token": token,
        "user": _user_payload(user),
        "server_version": SERVER_VERSION,
    }


@router.post("/auth/login")
def auth_login(payload: AuthCredentials, db: Session = Depends(get_db)) -> dict:
    username = payload.username.strip()
    user = get_user_by_username(db, username)
    if user is None or not verify_password(user, payload.password):
        raise HTTPException(status_code=401, detail="Неверный никнейм или пароль.")
    token = issue_token(db, user)
    return {
        "token": token,
        "user": _user_payload(user),
        "server_version": SERVER_VERSION,
    }


@router.get("/auth/me")
def auth_me(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    user = auth_user(db, authorization)
    if user is None:
        raise HTTPException(status_code=401, detail="Сессия не найдена.")
    return {
        "user": _user_payload(user),
        "server_version": SERVER_VERSION,
    }


@router.post("/auth/logout")
def auth_logout(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    if authorization:
        token = authorization.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        revoke_token(db, token)
    return {"ok": True}
