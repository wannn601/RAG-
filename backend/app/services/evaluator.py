"""评测系统：重建切片、串行跑多组配置、计算指标与失败降级。

说明：
- 评测跑在后台线程里，逐条写入 eval_results，进度写进 eval_runs.metrics.progress，
  前端轮询即可展示"第几条/总数"；
- 切换切分策略会删除并重建当前知识库的 chunks，评测结束后恢复用户原本的策略；
- 单条用例失败只记录 error 并跳过，不中断整轮评测。
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import Document, EvalCase, EvalResult, EvalRun, KnowledgeBase
from ..prompts import REFUSAL_TEXT, build_judge_prompt
from .embedding import write_chunks
from .generator import (
    build_system_prompt,
    collect_completion,
    estimate_tokens,
    map_citations,
    retrieve_references,
    should_refuse,
)
from .parser import parse_file
from .retrieval import RetrievedChunk, invalidate_bm25_cache

logger = logging.getLogger(__name__)

TOP_N = 4

DEFAULT_CONFIGS: list[dict] = [
    {"strategy": "fixed", "rerank": False},
    {"strategy": "fixed", "rerank": True},
    {"strategy": "paragraph", "rerank": False},
    {"strategy": "paragraph", "rerank": True},
    {"strategy": "recursive", "rerank": False},
    {"strategy": "recursive", "rerank": True},
]


# ---------------------------------------------------------------- 纯函数指标


def keyword_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in re.split(r"[|｜]", raw) if item.strip()]


def keyword_recall(keywords: list[str], contents: list[str]) -> float | None:
    """关键词在检索内容中的覆盖比例；没有关键词时返回 None（不计入平均）。"""
    if not keywords:
        return None
    merged = "\n".join(contents)
    hit = sum(1 for keyword in keywords if keyword and keyword in merged)
    return hit / len(keywords)


def retrieval_hit(
    chunks: list[RetrievedChunk], expected_doc: str | None, expected_page: int | None
) -> bool | None:
    """top4 中是否有片段命中期望文档且页码相差不超过 1。"""
    if not expected_doc:
        return None
    for chunk in chunks[:TOP_N]:
        if chunk.filename != expected_doc:
            continue
        if expected_page is None or chunk.page_no is None:
            return True
        if abs(chunk.page_no - expected_page) <= 1:
            return True
    return False


def citation_hit(citations: list[dict], expected_doc: str | None) -> float | None:
    """引用命中率：引用的片段属于期望文档的比例。"""
    if not expected_doc:
        return None
    if not citations:
        return 0.0
    hit = sum(1 for item in citations if item.get("filename") == expected_doc)
    return hit / len(citations)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    data = sorted(values)
    if len(data) == 1:
        return float(data[0])
    position = (len(data) - 1) * p / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(data[lower])
    return float(data[lower] + (data[upper] - data[lower]) * (position - lower))


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


# ---------------------------------------------------------------- 切片重建


def rebuild_chunks(db: Session, kb_id: int, strategy: str) -> int:
    """删除知识库现有切片，按指定策略对全部 ready 文档重新切分并重建向量。"""
    documents = (
        db.execute(
            select(Document).where(Document.kb_id == kb_id, Document.status == "ready")
        )
        .scalars()
        .all()
    )
    db.execute(text("DELETE FROM chunks WHERE kb_id = :kb_id"), {"kb_id": kb_id})
    db.commit()

    total = 0
    for document in documents:
        parsed = parse_file(Path(document.file_path), document.file_type)
        total += write_chunks(db, document, strategy, parsed.pages)
        db.commit()
    invalidate_bm25_cache(kb_id)
    logger.info("知识库 %s 已按 %s 策略重建 %s 个切片", kb_id, strategy, total)
    return total


# ---------------------------------------------------------------- LLM 评审


def _parse_json_object(raw: str) -> dict | None:
    match = re.search(r"\{.*\}", raw or "", re.S)
    if not match:
        return None
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def judge_answer(expected: str, predicted: str) -> tuple[int | None, str]:
    """LLM-as-judge 打分（1-5）；失败时返回 (None, 原因)，由调用方降级。"""
    from .generator import complete_once

    try:
        raw = complete_once(
            [{"role": "user", "content": build_judge_prompt(expected, predicted)}],
            max_tokens=200,
        )
        parsed = _parse_json_object(raw)
        if not parsed or "score" not in parsed:
            return None, "judge 输出无法解析"
        score = int(float(parsed["score"]))
        return max(1, min(5, score)), str(parsed.get("reason", ""))
    except Exception as exc:  # 网络/密钥/解析失败统一降级
        logger.warning("judge 调用失败：%s", exc)
        return None, str(exc)


def _keyword_containment(expected: str, predicted: str) -> float:
    """judge 不可用时的退化指标：期望答案关键词在回答中的包含率。"""
    keywords = [token for token in re.split(r"[\s，。、；：,.;:!?？]+", expected) if len(token) >= 2]
    if not keywords:
        return 0.0
    hit = sum(1 for keyword in keywords if keyword in predicted)
    return hit / len(keywords)


# ---------------------------------------------------------------- 单条评测


def _evaluate_case(
    db: Session, case: EvalCase, use_rerank: bool
) -> dict:
    """跑一条用例，返回 (回答, 检索结果, 指标, 耗时)。"""
    started = time.perf_counter()
    references, fallback = retrieve_references(db, case.kb_id, case.question, use_rerank)
    retrieved = [reference.chunk for reference in references]
    contents = [chunk.content for chunk in retrieved]
    usage: dict = {}

    if should_refuse(references, fallback, use_rerank):
        answer = REFUSAL_TEXT
        citations: list[dict] = []
    else:
        messages = [
            {"role": "system", "content": build_system_prompt(references)},
            {"role": "user", "content": case.question},
        ]
        answer = collect_completion(messages, usage)
        citations = map_citations(answer, references)

    latency_ms = int((time.perf_counter() - started) * 1000)
    tokens = int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
    if tokens == 0:
        tokens = estimate_tokens(answer)

    keywords = keyword_list(case.expected_keywords)
    hit = retrieval_hit(retrieved, case.expected_doc, case.expected_page)
    recall = keyword_recall(keywords, contents)
    citation_rate = citation_hit(citations, case.expected_doc)

    judge_score, judge_reason = judge_answer(case.expected_answer, answer)
    if judge_score is not None:
        correct = judge_score >= 4
    else:
        correct = _keyword_containment(case.expected_answer, answer) >= 0.6

    metrics = {
        "retrieval_hit": hit,
        "keyword_recall": recall,
        "citation_hit": citation_rate,
        "judge_score": judge_score,
        "judge_reason": judge_reason,
        "correct": correct,
        "tokens": tokens,
        "fallback_rerank": fallback,
        "citation_count": len(citations),
    }
    return {
        "answer": answer,
        "chunk_ids": [chunk.chunk_id for chunk in retrieved],
        "metrics": metrics,
        "latency_ms": latency_ms,
    }


# ---------------------------------------------------------------- 汇总


def _summarize(results: list[EvalResult]) -> dict:
    def collect(key: str) -> list[float]:
        values: list[float] = []
        for result in results:
            value = (result.metrics or {}).get(key)
            if value is None:
                continue
            values.append(float(value))
        return values

    hits = collect("retrieval_hit")
    recalls = collect("keyword_recall")
    citation_rates = collect("citation_hit")
    corrects = collect("correct")
    latencies = [float(result.latency_ms) for result in results]
    tokens = collect("tokens")

    return {
        "case_count": len(results),
        "error_count": sum(1 for result in results if (result.metrics or {}).get("error")),
        "retrieval_hit_rate": round(_mean(hits), 4),
        "keyword_recall": round(_mean(recalls), 4),
        "citation_hit_rate": round(_mean(citation_rates), 4),
        "answer_accuracy": round(_mean(corrects), 4),
        "p50_latency_ms": round(percentile(latencies, 50), 1),
        "p95_latency_ms": round(percentile(latencies, 95), 1),
        "avg_tokens": round(_mean(tokens), 1),
    }


def _update_progress(run: EvalRun, current: int, total: int, config: dict, db: Session) -> None:
    metrics = dict(run.metrics or {})
    metrics["progress"] = {"current": current, "total": total, **config}
    run.metrics = metrics
    db.commit()


# ---------------------------------------------------------------- 主流程


def run_eval(run_id: int) -> None:
    """后台执行整轮评测（串行，避免打爆模型接口）。"""
    db = SessionLocal()
    kb_id: int | None = None
    original_strategy: str | None = None
    try:
        run = db.get(EvalRun, run_id)
        if run is None:
            return
        kb_id = run.kb_id
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None:
            run.status = "failed"
            run.metrics = {"error": "知识库不存在"}
            db.commit()
            return
        original_strategy = kb.chunk_strategy

        raw_configs = run.config if isinstance(run.config, list) else run.config.get("configs", [])
        configs = [
            {"strategy": str(item.get("strategy", "recursive")), "rerank": bool(item.get("rerank"))}
            for item in raw_configs
        ] or DEFAULT_CONFIGS

        cases = (
            db.execute(select(EvalCase).where(EvalCase.kb_id == kb_id).order_by(EvalCase.id))
            .scalars()
            .all()
        )
        if not cases:
            run.status = "failed"
            run.metrics = {"error": "测试集为空，请先导入 CSV 测试集"}
            db.commit()
            return

        total_steps = len(configs) * len(cases)
        done = 0
        built_strategies: set[str] = {original_strategy}
        summaries: list[dict] = []

        for config in configs:
            strategy = config["strategy"]
            if strategy not in built_strategies:
                rebuild_chunks(db, kb_id, strategy)
                built_strategies.add(strategy)

            config_results: list[EvalResult] = []
            for case in cases:
                done += 1
                _update_progress(run, done, total_steps, config, db)
                try:
                    outcome = _evaluate_case(db, case, bool(config["rerank"]))
                    metrics = dict(outcome["metrics"])
                    metrics["config"] = config
                    row = EvalResult(
                        run_id=run_id,
                        case_id=case.id,
                        predicted_answer=outcome["answer"],
                        retrieved_chunk_ids=outcome["chunk_ids"],
                        metrics=metrics,
                        latency_ms=outcome["latency_ms"],
                    )
                except Exception as exc:
                    logger.warning("评测用例 %s 失败：%s", case.id, exc)
                    row = EvalResult(
                        run_id=run_id,
                        case_id=case.id,
                        predicted_answer=None,
                        retrieved_chunk_ids=[],
                        metrics={"config": config, "error": str(exc)[:500]},
                        latency_ms=0,
                    )
                db.add(row)
                db.flush()
                config_results.append(row)
                db.commit()

            summaries.append({**config, "metrics": _summarize(config_results)})

        run.metrics = {
            "configs": summaries,
            "case_count": len(cases),
            "progress": {"current": total_steps, "total": total_steps},
        }
        run.status = "done"
        db.commit()
    except Exception as exc:
        logger.exception("评测执行失败：%s", exc)
        db.rollback()
        run = db.get(EvalRun, run_id)
        if run is not None:
            run.status = "failed"
            metrics = dict(run.metrics or {})
            metrics["error"] = str(exc)[:1000]
            run.metrics = metrics
            db.commit()
    finally:
        # 恢复用户原本的切分策略
        if kb_id is not None and original_strategy is not None:
            try:
                kb = db.get(KnowledgeBase, kb_id)
                if kb is not None and kb.chunk_strategy != original_strategy:
                    rebuild_chunks(db, kb_id, original_strategy)
            except Exception as exc:
                logger.warning("恢复原始切分策略失败：%s", exc)
        db.close()
