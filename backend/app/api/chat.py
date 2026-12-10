"""问答接口：SSE 流式输出（citations → delta* → done / error）。"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..deps import get_current_user, load_owned_kb
from ..errors import AppError
from ..models import ChatSession, Message, User
from ..prompts import REFUSAL_TEXT
from ..schemas import ChatRequest
from ..services.generator import (
    build_system_prompt,
    chunk_to_result,
    estimate_tokens,
    map_citations,
    retrieve_references,
    should_refuse,
    stream_completion,
    to_citation,
)

router = APIRouter(prefix="/chat", tags=["问答"])
logger = logging.getLogger(__name__)

HISTORY_LIMIT = 6
HISTORY_MAX_CHARS = 2000
MAX_QUESTION_CHARS = 2000


def _load_history(db: Session, session_id: int) -> list[dict]:
    """最近 6 条消息（3 轮），按字符总量 2000 从最早开始丢弃，只保留 user/assistant。"""
    rows = list(
        db.execute(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.id.desc())
            .limit(HISTORY_LIMIT)
        )
        .scalars()
        .all()
    )
    rows.reverse()
    while rows and sum(len(message.content or "") for message in rows) > HISTORY_MAX_CHARS:
        rows.pop(0)
    return [
        {"role": message.role, "content": message.content}
        for message in rows
        if message.role in ("user", "assistant")
    ]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_answer(
    kb_id: int,
    session_id: int,
    question: str,
    history: list[dict],
    rerank_enabled: bool | None = None,
) -> Iterator[str]:
    """流式生成回答；异常统一转成 event: error，不让连接直接断开。"""
    db = SessionLocal()
    started = time.perf_counter()
    try:
        try:
            references, fallback = retrieve_references(
                db, kb_id, question, rerank_enabled=rerank_enabled
            )
        except AppError as exc:
            yield _sse("error", {"message": exc.message})
            return
        except Exception as exc:
            logger.exception("检索失败")
            yield _sse("error", {"message": f"检索失败：{exc}"})
            return

        refuse = should_refuse(references, fallback, rerank_enabled)
        candidates = [] if refuse else [to_citation(reference) for reference in references]
        yield _sse("citations", {"citations": candidates})

        usage: dict = {}
        prompt_text = ""
        if refuse:
            answer = REFUSAL_TEXT
            yield _sse("delta", {"text": answer})
        else:
            messages = (
                [{"role": "system", "content": build_system_prompt(references)}]
                + history
                + [{"role": "user", "content": question}]
            )
            prompt_text = "\n".join(message["content"] for message in messages)
            parts: list[str] = []
            try:
                for delta in stream_completion(messages, usage):
                    parts.append(delta)
                    yield _sse("delta", {"text": delta})
            except AppError as exc:
                yield _sse("error", {"message": exc.message})
                return
            except Exception as exc:
                logger.exception("模型调用失败")
                yield _sse("error", {"message": f"模型调用失败：{exc}"})
                return
            answer = "".join(parts)

        latency_ms = int((time.perf_counter() - started) * 1000)
        prompt_tokens = int(usage.get("prompt_tokens") or 0) or estimate_tokens(prompt_text)
        completion_tokens = int(usage.get("completion_tokens") or 0) or estimate_tokens(answer)
        citations = map_citations(answer, references)

        message = Message(
            session_id=session_id,
            role="assistant",
            content=answer,
            citations=citations,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
        )
        db.add(message)
        session = db.get(ChatSession, session_id)
        if session is not None:
            session.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(message)

        yield _sse(
            "done",
            {
                "message_id": message.id,
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                },
                "latency_ms": latency_ms,
                "retrieved": [chunk_to_result(reference.chunk) for reference in references],
            },
        )
    finally:
        db.close()


@router.post("/stream")
def chat_stream(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    kb = load_owned_kb(db, payload.kb_id, current_user.id)
    question = payload.question.strip()
    if not question:
        raise AppError("问题内容不能为空", code=400, status_code=400)
    if len(question) > MAX_QUESTION_CHARS:
        raise AppError(
            f"问题过长，请控制在 {MAX_QUESTION_CHARS} 字以内", code=400, status_code=400
        )

    if payload.session_id is not None:
        session = db.get(ChatSession, payload.session_id)
        if session is None or session.user_id != current_user.id or session.kb_id != kb.id:
            raise AppError("会话不存在", code=404, status_code=404)
        history = _load_history(db, session.id)
    else:
        session = ChatSession(
            kb_id=kb.id, user_id=current_user.id, title=question[:20] or "新会话"
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        history = []

    db.add(Message(session_id=session.id, role="user", content=question))
    session.updated_at = datetime.now(timezone.utc)
    db.commit()

    session_id = session.id
    kb_id = kb.id
    return StreamingResponse(
        _stream_answer(kb_id, session_id, question, history, rerank_enabled=payload.rerank),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Session-Id": str(session_id)},
    )
