"""知识库接口：增删查。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, load_owned_kb
from ..errors import AppError, ok
from ..models import Chunk, Document, KnowledgeBase, User
from ..schemas import KbCreate, KbOut
from ..services.retrieval import invalidate_bm25_cache

router = APIRouter(prefix="/kb", tags=["知识库"])


def _counts(db: Session, kb_ids: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    """批量统计文档数与切片数，避免 N+1 查询。"""
    if not kb_ids:
        return {}, {}
    doc_rows = db.execute(
        select(Document.kb_id, func.count(Document.id))
        .where(Document.kb_id.in_(kb_ids))
        .group_by(Document.kb_id)
    ).all()
    chunk_rows = db.execute(
        select(Chunk.kb_id, func.count(Chunk.id))
        .where(Chunk.kb_id.in_(kb_ids))
        .group_by(Chunk.kb_id)
    ).all()
    return (
        {row[0]: int(row[1]) for row in doc_rows},
        {row[0]: int(row[1]) for row in chunk_rows},
    )


def _to_out(kb: KnowledgeBase, doc_count: int = 0, chunk_count: int = 0) -> dict:
    data = KbOut.model_validate(kb).model_dump()
    data["document_count"] = doc_count
    data["chunk_count"] = chunk_count
    return data


@router.post("")
def create_kb(
    payload: KbCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    name = payload.name.strip()
    if not name:
        raise AppError("知识库名称不能为空", code=400, status_code=400)
    kb = KnowledgeBase(
        user_id=current_user.id,
        name=name,
        description=(payload.description or "").strip() or None,
        chunk_strategy=payload.chunk_strategy,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return ok(_to_out(kb))


@router.get("")
def list_kb(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> dict:
    kbs = (
        db.execute(
            select(KnowledgeBase)
            .where(KnowledgeBase.user_id == current_user.id)
            .order_by(KnowledgeBase.id.desc())
        )
        .scalars()
        .all()
    )
    doc_counts, chunk_counts = _counts(db, [kb.id for kb in kbs])
    return ok([_to_out(kb, doc_counts.get(kb.id, 0), chunk_counts.get(kb.id, 0)) for kb in kbs])


@router.get("/{kb_id}")
def get_kb(
    kb_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    kb = load_owned_kb(db, kb_id, current_user.id)
    doc_counts, chunk_counts = _counts(db, [kb.id])
    return ok(_to_out(kb, doc_counts.get(kb.id, 0), chunk_counts.get(kb.id, 0)))


@router.delete("/{kb_id}")
def delete_kb(
    kb_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    kb = load_owned_kb(db, kb_id, current_user.id)
    file_paths = [
        row[0]
        for row in db.execute(select(Document.file_path).where(Document.kb_id == kb_id)).all()
    ]

    db.delete(kb)
    db.commit()

    # 数据库行由外键级联删除，磁盘文件单独清理
    for raw_path in file_paths:
        try:
            Path(raw_path).unlink(missing_ok=True)
        except OSError:
            pass
    invalidate_bm25_cache(kb_id)
    return ok({"deleted": kb_id})
