"""混合检索：向量检索 + BM25 + RRF 融合。"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, replace

import jieba
from rank_bm25 import BM25Okapi
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from .embedding import embed_texts, vector_literal

logger = logging.getLogger(__name__)

_VECTOR_SQL = """
SELECT c.id AS chunk_id,
       c.document_id,
       d.filename,
       c.page_no,
       c.content,
       1 - (c.embedding <=> CAST(:vec AS vector)) AS score
FROM chunks c
JOIN documents d ON d.id = c.document_id
WHERE c.kb_id = :kb_id
  AND c.embedding IS NOT NULL
ORDER BY c.embedding <=> CAST(:vec AS vector)
LIMIT :limit
"""

_CHUNK_SQL = """
SELECT c.id AS chunk_id, c.document_id, d.filename, c.page_no, c.content
FROM chunks c
JOIN documents d ON d.id = c.document_id
WHERE c.kb_id = :kb_id
ORDER BY c.id
"""


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    filename: str
    page_no: int | None
    content: str
    score: float = 0.0

    def with_score(self, score: float) -> "RetrievedChunk":
        return replace(self, score=score)


# BM25 索引按知识库缓存：{kb_id: ((切片数, 最大切片id), 索引, 切片列表)}
_BM25_CACHE: dict[int, tuple[tuple[int, int], BM25Okapi | None, list[RetrievedChunk]]] = {}
_BM25_LOCK = threading.Lock()


def invalidate_bm25_cache(kb_id: int | None) -> None:
    """切片变化后清理缓存（入库/删除文档/重建切片时调用）。"""
    if kb_id is None:
        return
    with _BM25_LOCK:
        _BM25_CACHE.pop(kb_id, None)


def _chunk_stats(db: Session, kb_id: int) -> tuple[int, int]:
    row = db.execute(
        text("SELECT count(*), coalesce(max(id), 0) FROM chunks WHERE kb_id = :kb_id"),
        {"kb_id": kb_id},
    ).one()
    return int(row[0]), int(row[1])


def vector_search(
    db: Session, kb_id: int, query_vector: list[float], top_k: int | None = None
) -> list[RetrievedChunk]:
    """按余弦距离取前 top_k 条切片。"""
    limit = top_k or settings.vector_top_k
    rows = db.execute(
        text(_VECTOR_SQL), {"kb_id": kb_id, "vec": vector_literal(query_vector), "limit": limit}
    ).mappings()
    return [
        RetrievedChunk(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            filename=row["filename"],
            page_no=row["page_no"],
            content=row["content"],
            score=float(row["score"] or 0.0),
        )
        for row in rows
    ]


def _tokenize(text_value: str) -> list[str]:
    return [token for token in jieba.lcut_for_search(text_value) if token.strip()]


def _build_bm25(candidates: list[RetrievedChunk]) -> BM25Okapi | None:
    if not candidates:
        return None
    corpus = [_tokenize(item.content) for item in candidates]
    if not any(corpus):
        return None
    return BM25Okapi(corpus)


def _load_bm25_index(
    db: Session, kb_id: int
) -> tuple[BM25Okapi | None, list[RetrievedChunk]]:
    """加载（或复用缓存的）知识库 BM25 索引。"""
    signature = _chunk_stats(db, kb_id)
    with _BM25_LOCK:
        cached = _BM25_CACHE.get(kb_id)
    if cached is not None and cached[0] == signature:
        return cached[1], cached[2]

    rows = db.execute(text(_CHUNK_SQL), {"kb_id": kb_id}).mappings().all()
    candidates = [
        RetrievedChunk(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            filename=row["filename"],
            page_no=row["page_no"],
            content=row["content"],
        )
        for row in rows
    ]
    index = _build_bm25(candidates)
    with _BM25_LOCK:
        _BM25_CACHE[kb_id] = (signature, index, candidates)
    return index, candidates


def bm25_search(
    db: Session,
    kb_id: int,
    question: str,
    top_k: int | None = None,
    fallback_candidates: list[RetrievedChunk] | None = None,
) -> list[RetrievedChunk]:
    """关键词检索。切片数超过阈值时只对给定的候选集做局部 BM25，控制内存。"""
    limit = top_k or settings.bm25_top_k
    chunk_count, _ = _chunk_stats(db, kb_id)
    if chunk_count == 0:
        return []

    if chunk_count > settings.bm25_max_chunks:
        candidates = list(fallback_candidates or [])
        index = _build_bm25(candidates)
        logger.info("知识库 %s 切片数 %s 超过阈值，BM25 退化为局部检索", kb_id, chunk_count)
    else:
        index, candidates = _load_bm25_index(db, kb_id)

    if index is None or not candidates:
        return []

    query_tokens = _tokenize(question)
    if not query_tokens:
        return []
    scores = index.get_scores(query_tokens)

    ranked = sorted(range(len(candidates)), key=lambda i: float(scores[i]), reverse=True)
    results: list[RetrievedChunk] = []
    for index_position in ranked[:limit]:
        score = float(scores[index_position])
        if score <= 0:
            continue
        results.append(candidates[index_position].with_score(score))
    return results


def rrf_fuse(
    ranked_lists: list[list[RetrievedChunk]],
    k: int | None = None,
    top_n: int | None = None,
) -> list[RetrievedChunk]:
    """RRF 融合：score = Σ 1 / (k + rank_i)，rank 从 1 开始。"""
    rrf_k = k if k is not None else settings.rrf_k
    limit = top_n if top_n is not None else settings.vector_top_k

    scores: dict[int, float] = {}
    chunks: dict[int, RetrievedChunk] = {}
    for results in ranked_lists:
        for rank, item in enumerate(results, start=1):
            if item.chunk_id not in chunks:
                chunks[item.chunk_id] = item
            scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + 1.0 / (rrf_k + rank)

    merged = [chunks[chunk_id].with_score(score) for chunk_id, score in scores.items()]
    merged.sort(key=lambda item: item.score, reverse=True)
    return merged[:limit]


def hybrid_retrieve(db: Session, kb_id: int, question: str) -> list[RetrievedChunk]:
    """向量 + BM25 双路召回后 RRF 融合，返回融合后的前 20 条。"""
    query_vector = embed_texts([question])[0]
    vector_results = vector_search(db, kb_id, query_vector, settings.vector_top_k)

    # 切片数超过阈值时，BM25 只在向量召回的前 500 条候选上计算，控制内存占用
    candidates = vector_results
    chunk_count, _ = _chunk_stats(db, kb_id)
    if chunk_count > settings.bm25_max_chunks:
        candidates = vector_search(db, kb_id, query_vector, min(500, chunk_count))

    bm25_results = bm25_search(
        db, kb_id, question, settings.bm25_top_k, fallback_candidates=candidates
    )
    return rrf_fuse(
        [vector_results, bm25_results],
        k=settings.rrf_k,
        top_n=settings.vector_top_k,
    )
