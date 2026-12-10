"""检索调试接口：独立测量检索效果，不经过大模型生成。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import get_current_user, load_owned_kb
from ..errors import ok
from ..models import User
from ..services.generator import chunk_to_result, search_chunks

router = APIRouter(prefix="/retrieval", tags=["检索"])

MAX_QUERY_CHARS = 2000


@router.get("/search")
def search(
    kb_id: int = Query(..., ge=1, description="知识库 ID"),
    query: str = Query(..., min_length=1, max_length=MAX_QUERY_CHARS, description="检索问题"),
    top_k: int = Query(4, ge=1, le=50, description="返回条数"),
    rerank: bool | None = Query(None, description="是否重排，不传则用环境变量默认值"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """走与 /chat/stream 完全相同的检索链路，返回最终排序的前 top_k 条。"""
    load_owned_kb(db, kb_id, current_user.id)

    chunks, fallback = search_chunks(db, kb_id, query, top_k=top_k, rerank_enabled=rerank)
    rerank_enabled = settings.rerank_enabled if rerank is None else rerank

    return ok(
        {
            "results": [chunk_to_result(chunk) for chunk in chunks],
            "rerank_applied": bool(rerank_enabled) and not fallback,
            "rerank_fallback": fallback,
        }
    )
