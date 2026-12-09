"""Embedding 调用与文档入库后台流程。"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..errors import AppError
from ..models import Chunk, Document, KnowledgeBase
from .chunker import chunk_pages
from .parser import parse_file

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
RETRY_BACKOFF = (1.0, 2.0)


def vector_literal(vector: list[float]) -> str:
    """把向量转成 pgvector 可接受的字符串 '[0.1,0.2,...]'。"""
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"


def _request_batch(batch: list[str]) -> list[list[float]]:
    url = f"{settings.embedding_base_url}/embeddings"
    payload = {"model": settings.embedding_model, "input": batch}
    headers = {"Authorization": f"Bearer {settings.embedding_api_key}"}
    with httpx.Client(timeout=60.0) as client:
        response = client.post(url, json=payload, headers=headers)
    if response.status_code >= 400:
        raise RuntimeError(f"Embedding 接口返回 {response.status_code}：{response.text[:200]}")

    body = response.json()
    items = body.get("data") or []
    if len(items) != len(batch):
        raise RuntimeError("Embedding 返回条数与输入条数不一致")
    items = sorted(items, key=lambda item: item.get("index", 0))

    vectors: list[list[float]] = []
    for item in items:
        vector = item.get("embedding") or []
        if len(vector) != settings.embedding_dim:
            raise RuntimeError(
                f"Embedding 维度为 {len(vector)}，与配置的 {settings.embedding_dim} 维不一致"
            )
        vectors.append([float(value) for value in vector])
    return vectors


def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量获取向量：按 EMBEDDING_BATCH 分批，失败重试 2 次（1s、2s 退避）。"""
    if not texts:
        return []
    if not settings.embedding_api_key:
        raise AppError(
            "未配置模型服务密钥（EMBEDDING_API_KEY），无法向量化文档", code=500, status_code=500
        )

    vectors: list[list[float]] = []
    batch_size = max(1, settings.embedding_batch)
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                vectors.extend(_request_batch(batch))
                last_error = None
                break
            except Exception as exc:  # 网络错误与接口错误都重试
                last_error = exc
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_BACKOFF[attempt])
        if last_error is not None:
            raise AppError(f"Embedding 调用失败：{last_error}", code=500, status_code=500)
    return vectors


def write_chunks(db: Session, document: Document, strategy: str, parsed_pages: list) -> int:
    """切分 + 向量化 + 写入 chunks，返回写入条数。"""
    drafts = chunk_pages(parsed_pages, strategy)
    if not drafts:
        raise AppError("文档内容为空，未产生任何切片", code=400, status_code=400)

    vectors = embed_texts([draft.content for draft in drafts])

    db.execute(text("DELETE FROM chunks WHERE document_id = :doc_id"), {"doc_id": document.id})
    db.flush()

    rows = [
        Chunk(
            kb_id=document.kb_id,
            document_id=document.id,
            chunk_index=draft.chunk_index,
            page_no=draft.page_no,
            content=draft.content,
            char_count=len(draft.content),
            meta=draft.meta,
        )
        for draft in drafts
    ]
    db.add_all(rows)
    db.flush()

    updates = [
        {"chunk_id": row.id, "vec": vector_literal(vector)} for row, vector in zip(rows, vectors)
    ]
    db.execute(
        text("UPDATE chunks SET embedding = CAST(:vec AS vector) WHERE id = :chunk_id"), updates
    )
    return len(rows)


def index_document(document_id: int) -> None:
    """后台任务：解析 → 切分 → 向量化 → 入库，并维护文档状态。"""
    db = SessionLocal()
    try:
        document = db.get(Document, document_id)
        if document is None:
            return
        kb = db.get(KnowledgeBase, document.kb_id)
        strategy = kb.chunk_strategy if kb else "recursive"

        try:
            document.status = "parsing"
            document.error_message = None
            db.commit()

            parsed = parse_file(Path(document.file_path), document.file_type)
            document.page_count = parsed.page_count
            document.status = "indexing"
            db.commit()

            write_chunks(db, document, strategy, parsed.pages)
            db.commit()

            document.status = "ready"
            document.error_message = None
            db.commit()
            logger.info("文档 %s 入库完成", document.id)
        except Exception as exc:
            db.rollback()
            logger.warning("文档 %s 入库失败：%s", document_id, exc)
            failed = db.get(Document, document_id)
            if failed is not None:
                failed.status = "failed"
                failed.error_message = str(exc)[:1000]
                db.commit()
        finally:
            # 局部导入避免与 retrieval 模块互相引用
            from .retrieval import invalidate_bm25_cache

            invalidate_bm25_cache(document.kb_id)
    finally:
        db.close()
