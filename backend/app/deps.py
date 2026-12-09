"""鉴权相关的公共依赖：密码哈希、JWT 签发与校验、当前用户。

注意：passlib 1.7.4 在 bcrypt>=4.1 时会打印版本兼容警告，requirements.txt 已锁定
bcrypt==4.0.1；这里仍然显式截断密码到 72 字节以内，避免 5.x 直接报错。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .errors import AppError
from .models import KnowledgeBase, User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return pwd_context.hash(password[:72])


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return pwd_context.verify(password[:72], password_hash)
    except ValueError:
        return False


def create_access_token(user_id: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": str(user_id), "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> int:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise AppError("登录已过期，请重新登录", code=401, status_code=401) from exc
    except jwt.PyJWTError as exc:
        raise AppError("无效的登录凭证", code=401, status_code=401) from exc
    try:
        return int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError("无效的登录凭证", code=401, status_code=401) from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """校验 Bearer Token，返回当前用户。"""
    if credentials is None or not credentials.credentials:
        raise AppError("未登录或缺少访问令牌", code=401, status_code=401)
    user_id = decode_access_token(credentials.credentials)
    user = db.get(User, user_id)
    if user is None:
        raise AppError("用户不存在", code=401, status_code=401)
    return user


def load_owned_kb(db: Session, kb_id: int, user_id: int) -> KnowledgeBase:
    """取出属于当前用户的知识库，否则 404（不暴露他人资源是否存在）。"""
    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.user_id != user_id:
        raise AppError("知识库不存在", code=404, status_code=404)
    return kb
