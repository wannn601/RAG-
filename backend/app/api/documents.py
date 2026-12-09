"""文档接口：上传、状态查询、删除、切片预览。"""

from __future__ import annotations

import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import get_current_user, load_owned_kb
from ..errors import AppError, ok
from ..models import Chunk, Document, KnowledgeBase, User
from ..schemas import ChunkOut, DocumentOut
from ..services.embedding import index_document
from ..services.parser import SUPPORTED_EXTENSIONS, detect_file_type
from ..services.retrieval import invalidate_bm25_cache

router = APIRouter(tags=["文档"])

ALLOWED_EXTENSIONS = "、".join(sorted(SUPPORTED_EXTENSIONS))


def _to_out(document: Document) -> dict:
    return DocumentOut.model_validate(document).model_dump()


def _load_owned_document(db: Session, doc_id: int, user_id: int) -> Document:
    document = db.get(Document, doc_id)
    if document is None:
        raise AppError("文档不存在", code=404, status_code=404)
    load_owned_kb(db, document.kb_id, user_id)
    return document


@router.post("/kb/{kb_id}/documents")
async def upload_document(
    kb_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    kb: KnowledgeBase = load_owned_kb(db, kb_id, current_user.id)

    filename = Path(file.filename or "").name
    if not filename:
        raise AppError("文件名不能为空", code=400, status_code=400)
    file_type = detect_file_type(filename)
    if file_type is None:
        raise AppError(f"不支持的文件类型，仅支持 {ALLOWED_EXTENSIONS}", code=400, status_code=400)

    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{Path(filename).suffix.lower()}"
    stored_path = settings.upload_dir / stored_name

    size = 0
    try:
        with stored_path.open("wb") as target:
            while True:
                block = await file.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > settings.max_upload_bytes:
                    raise AppError(
                        f"文件超过 {settings.max_upload_mb}MB 限制", code=400, status_code=400
                    )
                target.write(block)
    except AppError:
        stored_path.unlink(missing_ok=True)
        raise
    except OSError as exc:
        stored_path.unlink(missing_ok=True)
        raise AppError(f"文件保存失败：{exc}", code=500, status_code=500) from exc

    if size == 0:
        stored_path.unlink(missing_ok=True)
        raise AppError("上传的文件为空", code=400, status_code=400)

    document = Document(
        kb_id=kb.id,
        filename=filename,
        file_path=str(stored_path),
        file_type=file_type,
        file_size=size,
        status="pending",
    )
    db.add(document)
    db.commit()
    db.refresh(document)

    # 解析与向量化放到后台线程，接口立即返回
    thread = threading.Thread(target=index_document, args=(document.id,), daemon=True)
    thread.start()

    return ok(_to_out(document))


@router.get("/kb/{kb_id}/documents")
def list_documents(
    kb_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    load_owned_kb(db, kb_id, current_user.id)
    documents = (
        db.execute(
            select(Document).where(Document.kb_id == kb_id).order_by(Document.id.desc())
        )
        .scalars()
        .all()
    )
    return ok([_to_out(document) for document in documents])


@router.get("/documents/{doc_id}")
def get_document(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    document = _load_owned_document(db, doc_id, current_user.id)
    return ok(_to_out(document))


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    document = _load_owned_document(db, doc_id, current_user.id)
    kb_id = document.kb_id
    file_path = document.file_path
    db.delete(document)
    db.commit()
    try:
        Path(file_path).unlink(missing_ok=True)
    except OSError:
        pass
    invalidate_bm25_cache(kb_id)
    return ok({"deleted": doc_id})


@router.get("/documents/{doc_id}/chunks")
def list_chunks(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    document = _load_owned_document(db, doc_id, current_user.id)
    chunks = (
        db.execute(
            select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.chunk_index)
        )
        .scalars()
        .all()
    )
    return ok([ChunkOut.model_validate(chunk).model_dump() for chunk in chunks])
