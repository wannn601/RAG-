"""鉴权接口：注册、登录、当前用户。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import create_access_token, get_current_user, hash_password, verify_password
from ..errors import AppError, ok
from ..models import User
from ..schemas import LoginRequest, RegisterRequest, TokenOut, UserOut

router = APIRouter(prefix="/auth", tags=["鉴权"])

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/register")
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> dict:
    email = payload.email.strip().lower()
    if not EMAIL_PATTERN.match(email):
        raise AppError("邮箱格式不正确", code=400, status_code=400)
    if len(payload.password) < 6:
        raise AppError("密码长度至少 6 位", code=400, status_code=400)

    existing = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if existing is not None:
        raise AppError("该邮箱已被注册", code=400, status_code=400)

    user = User(email=email, password_hash=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return ok(UserOut.model_validate(user).model_dump())


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    email = payload.email.strip().lower()
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppError("邮箱或密码错误", code=401, status_code=401)
    token = create_access_token(user.id)
    return ok(TokenOut(access_token=token).model_dump())


@router.get("/me")
def me(current_user: User = Depends(get_current_user)) -> dict:
    return ok(UserOut.model_validate(current_user).model_dump())
