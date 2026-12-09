"""会话接口：列表、历史消息、删除。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, load_owned_kb
from ..errors import AppError, ok
from ..models import ChatSession, Message, User
from ..schemas import MessageOut, SessionOut

router = APIRouter(prefix="/sessions", tags=["会话"])


def _load_owned_session(db: Session, session_id: int, user_id: int) -> ChatSession:
    session = db.get(ChatSession, session_id)
    if session is None or session.user_id != user_id:
        raise AppError("会话不存在", code=404, status_code=404)
    return session


@router.get("")
def list_sessions(
    kb_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    load_owned_kb(db, kb_id, current_user.id)
    sessions = (
        db.execute(
            select(ChatSession)
            .where(ChatSession.kb_id == kb_id, ChatSession.user_id == current_user.id)
            .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
        )
        .scalars()
        .all()
    )
    return ok([SessionOut.model_validate(session).model_dump() for session in sessions])


@router.get("/{session_id}/messages")
def list_messages(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    session = _load_owned_session(db, session_id, current_user.id)
    messages = (
        db.execute(
            select(Message).where(Message.session_id == session.id).order_by(Message.id)
        )
        .scalars()
        .all()
    )
    return ok([MessageOut.model_validate(message).model_dump() for message in messages])


@router.delete("/{session_id}")
def delete_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    session = _load_owned_session(db, session_id, current_user.id)
    db.delete(session)
    db.commit()
    return ok({"deleted": session_id})
