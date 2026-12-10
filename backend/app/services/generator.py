"""生成与引用：参考资料编排、流式调用模型、引用映射。"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import AppError
from ..prompts import SYSTEM_PROMPT
from .retrieval import RetrievedChunk

logger = logging.getLogger(__name__)

MAX_REFERENCES = 4
PER_REFERENCE_CHARS = 1200
TOTAL_REFERENCE_CHARS = 5000

CITATION_PATTERN = re.compile(r"\[(\d{1,3})\]")

_TOKEN_ENCODER = None


@dataclass
class Reference:
    """一条参考资料：index 即回答中 [n] 的编号。"""

    index: int
    chunk: RetrievedChunk
    prompt_text: str


def estimate_tokens(text_value: str) -> int:
    """token 估算：优先 tiktoken，不可用时按字符数 / 1.6 近似。"""
    if not text_value:
        return 0
    global _TOKEN_ENCODER
    try:
        import tiktoken

        if _TOKEN_ENCODER is None:
            _TOKEN_ENCODER = tiktoken.get_encoding("cl100k_base")
        return len(_TOKEN_ENCODER.encode(text_value))
    except Exception:
        return max(1, int(len(text_value) / 1.6))


def select_references(
    chunks: list[RetrievedChunk],
    max_n: int = MAX_REFERENCES,
    per_chunk_chars: int = PER_REFERENCE_CHARS,
    total_chars: int = TOTAL_REFERENCE_CHARS,
) -> list[Reference]:
    """按重排顺序编号，单条截断到 1200 字符，总长不超过 5000 字符。"""
    references: list[Reference] = []
    total = 0
    for chunk in chunks[:max_n]:
        text_value = chunk.content.strip()
        if len(text_value) > per_chunk_chars:
            text_value = text_value[:per_chunk_chars] + "…"
        remaining = total_chars - total
        if remaining <= 0:
            break
        if len(text_value) > remaining:
            text_value = text_value[:remaining]
        references.append(
            Reference(index=len(references) + 1, chunk=chunk, prompt_text=text_value)
        )
        total += len(text_value)
    return references


def build_system_prompt(references: list[Reference]) -> str:
    """拼接系统提示词与【参考资料】区块。"""
    blocks: list[str] = [SYSTEM_PROMPT, "", "【参考资料】"]
    for reference in references:
        chunk = reference.chunk
        page = f" 第{chunk.page_no}页" if chunk.page_no else ""
        blocks.append(f"[{reference.index}]（来源：{chunk.filename}{page}）")
        blocks.append(reference.prompt_text)
        blocks.append("")
    return "\n".join(blocks).strip()


def to_citation(reference: Reference) -> dict:
    chunk = reference.chunk
    return {
        "index": reference.index,
        "chunk_id": chunk.chunk_id,
        "document_id": chunk.document_id,
        "filename": chunk.filename,
        "page_no": chunk.page_no,
        "content": chunk.content,
    }


def chunk_to_result(chunk: RetrievedChunk) -> dict:
    """检索结果的统一结构（检索调试接口与 done.retrieved 共用）。"""
    return {
        "chunk_id": chunk.chunk_id,
        "document_id": chunk.document_id,
        "filename": chunk.filename,
        "page_no": chunk.page_no,
        "score": round(float(chunk.score), 6),
        "content": chunk.content,
    }


def search_chunks(
    db: Session,
    kb_id: int,
    query: str,
    top_k: int = 4,
    rerank_enabled: bool | None = None,
) -> tuple[list[RetrievedChunk], bool]:
    """与正式问答完全一致的检索链路：向量 + BM25 + RRF →（可选）Rerank。"""
    from .rerank import rerank_chunks
    from .retrieval import hybrid_retrieve

    chunks = hybrid_retrieve(db, kb_id, query)
    return rerank_chunks(query, chunks, top_n=top_k, enabled=rerank_enabled)


def map_citations(answer: str, references: list[Reference]) -> list[dict]:
    """把回答中出现的 [n] 映射回切片；越界编号与重复编号被忽略。"""
    seen: list[int] = []
    for match in CITATION_PATTERN.finditer(answer or ""):
        index = int(match.group(1))
        if 1 <= index <= len(references) and index not in seen:
            seen.append(index)
    return [to_citation(references[index - 1]) for index in sorted(seen)]


def _payload(messages: list[dict], stream: bool) -> dict:
    return {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": settings.llm_temperature,
        "max_tokens": settings.llm_max_tokens,
        "stream": stream,
    }


def _require_llm() -> None:
    if not settings.llm_api_key:
        raise AppError(
            "未配置模型服务密钥（LLM_API_KEY），无法生成回答", code=500, status_code=500
        )


def stream_completion(messages: list[dict], usage: dict) -> Iterator[str]:
    """流式调用对话模型，逐段产出增量文本，usage 通过可变字典回填。"""
    _require_llm()
    payload = _payload(messages, stream=True)
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    url = f"{settings.llm_base_url}/chat/completions"

    with httpx.Client(timeout=settings.llm_timeout) as client:
        with client.stream("POST", url, json=payload, headers=headers) as response:
            if response.status_code >= 400:
                detail = response.read().decode("utf-8", errors="ignore")[:300]
                raise RuntimeError(f"对话模型返回 {response.status_code}：{detail}")
            for raw_line in response.iter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[len("data:") :].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if chunk.get("usage"):
                    usage.update(chunk["usage"])
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield content


def complete_once(messages: list[dict], max_tokens: int | None = None) -> str:
    """非流式调用（用于 LLM-as-judge 等短输出场景）。"""
    _require_llm()
    payload = _payload(messages, stream=False)
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
    url = f"{settings.llm_base_url}/chat/completions"
    with httpx.Client(timeout=settings.llm_timeout) as client:
        response = client.post(url, json=payload, headers=headers)
    if response.status_code >= 400:
        raise RuntimeError(f"对话模型返回 {response.status_code}：{response.text[:200]}")
    body = response.json()
    choices = body.get("choices") or []
    if not choices:
        return ""
    return (choices[0].get("message") or {}).get("content") or ""


def collect_completion(messages: list[dict], usage: dict) -> str:
    """把流式输出收集为完整文本（评测与拒答场景复用）。"""
    return "".join(stream_completion(messages, usage))


def retrieve_references(
    db: Session,
    kb_id: int,
    question: str,
    rerank_enabled: bool | None = None,
) -> tuple[list[Reference], bool]:
    """混合检索 → 重排 → 编号，返回 (参考资料, 是否重排降级)。"""
    from .rerank import rerank_chunks
    from .retrieval import hybrid_retrieve

    chunks = hybrid_retrieve(db, kb_id, question)
    reranked, fallback = rerank_chunks(
        question, chunks, top_n=settings.rerank_top_n, enabled=rerank_enabled
    )
    return select_references(reranked), fallback


def should_refuse(
    references: list[Reference], fallback: bool, rerank_enabled: bool | None = None
) -> bool:
    """拒答判断：无检索结果，或重排最高分低于阈值。"""
    if not references:
        return True
    use_rerank = settings.rerank_enabled if rerank_enabled is None else rerank_enabled
    if not use_rerank or fallback:
        return False
    return references[0].chunk.score < settings.rerank_min_score
