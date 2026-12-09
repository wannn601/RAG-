"""Rerank 重排：调用失败时降级为不重排，绝不影响问答主流程。"""

from __future__ import annotations

import logging

import httpx

from ..config import settings
from .retrieval import RetrievedChunk

logger = logging.getLogger(__name__)


def _parse_results(body: dict) -> list[dict]:
    """兼容 results / data 两种返回结构。"""
    results = body.get("results")
    if isinstance(results, list):
        return results
    data = body.get("data")
    if isinstance(data, list):
        return data
    return []


def rerank_chunks(
    query: str,
    chunks: list[RetrievedChunk],
    top_n: int | None = None,
    enabled: bool | None = None,
) -> tuple[list[RetrievedChunk], bool]:
    """返回 (重排后的切片, 是否发生降级)。enabled 为空时跟随全局配置。"""
    limit = top_n or settings.rerank_top_n
    if not chunks:
        return [], False
    use_rerank = settings.rerank_enabled if enabled is None else enabled
    if not use_rerank:
        return chunks[:limit], False
    if not settings.rerank_api_key:
        logger.warning("rerank_fallback：未配置 RERANK_API_KEY，跳过重排")
        return chunks[:limit], True

    payload = {
        "model": settings.rerank_model,
        "query": query,
        "documents": [chunk.content for chunk in chunks],
        "top_n": limit,
    }
    headers = {"Authorization": f"Bearer {settings.rerank_api_key}"}
    try:
        with httpx.Client(timeout=30.0) as client:
            response = client.post(
                f"{settings.rerank_base_url}/rerank", json=payload, headers=headers
            )
        response.raise_for_status()
        results = _parse_results(response.json())
        scored: list[tuple[float, int]] = []
        for item in results:
            index = item.get("index")
            score = item.get("relevance_score", item.get("score"))
            if index is None or score is None:
                continue
            index = int(index)
            if 0 <= index < len(chunks):
                scored.append((float(score), index))
        if not scored:
            raise RuntimeError("Rerank 返回结果为空")
        scored.sort(key=lambda pair: pair[0], reverse=True)
        reranked = [chunks[index].with_score(score) for score, index in scored[:limit]]
        return reranked, False
    except Exception as exc:
        logger.warning("rerank_fallback：重排调用失败，降级为不重排（%s）", exc)
        return chunks[:limit], True
