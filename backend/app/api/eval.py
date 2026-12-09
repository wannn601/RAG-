"""评测接口：测试集导入、启动评测、结果查询与 Markdown 导出。"""

from __future__ import annotations

import csv
import io
import threading
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, load_owned_kb
from ..errors import AppError, ok
from ..models import EvalCase, EvalResult, EvalRun, KnowledgeBase, User
from ..schemas import EvalCaseOut, EvalRunDetail, EvalRunOut, EvalRunRequest
from ..services.evaluator import DEFAULT_CONFIGS, run_eval

router = APIRouter(prefix="/eval", tags=["评测"])

REQUIRED_COLUMNS = {"question", "expected_answer"}


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


@router.post("/cases/import")
async def import_cases(
    kb_id: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    kb = load_owned_kb(db, kb_id, current_user.id)
    raw = await file.read()
    if not raw:
        raise AppError("CSV 文件为空", code=400, status_code=400)

    try:
        reader = csv.DictReader(io.StringIO(_decode(raw)))
        fieldnames = {(name or "").strip() for name in (reader.fieldnames or [])}
        if not REQUIRED_COLUMNS.issubset(fieldnames):
            raise AppError(
                "CSV 表头不正确，至少需要 question 与 expected_answer 两列",
                code=400,
                status_code=400,
            )
        rows = list(reader)
    except csv.Error as exc:
        raise AppError(f"CSV 解析失败：{exc}", code=400, status_code=400) from exc

    imported = 0
    skipped = 0
    for row in rows:
        question = (row.get("question") or "").strip()
        expected = (row.get("expected_answer") or "").strip()
        if not question or not expected:
            skipped += 1
            continue
        page_raw = (row.get("expected_page") or "").strip()
        try:
            expected_page = int(page_raw) if page_raw else None
        except ValueError:
            expected_page = None
        db.add(
            EvalCase(
                kb_id=kb.id,
                question=question,
                expected_answer=expected,
                expected_doc=(row.get("expected_doc") or "").strip() or None,
                expected_page=expected_page,
                expected_keywords=(row.get("expected_keywords") or "").strip() or None,
            )
        )
        imported += 1
    db.commit()
    return ok({"imported": imported, "skipped": skipped, "total": len(rows)})


@router.get("/cases")
def list_cases(
    kb_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    load_owned_kb(db, kb_id, current_user.id)
    cases = (
        db.execute(select(EvalCase).where(EvalCase.kb_id == kb_id).order_by(EvalCase.id))
        .scalars()
        .all()
    )
    return ok([EvalCaseOut.model_validate(case).model_dump() for case in cases])


@router.post("/run")
def start_run(
    payload: EvalRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    kb: KnowledgeBase = load_owned_kb(db, payload.kb_id, current_user.id)
    cases = db.execute(
        select(EvalCase.id).where(EvalCase.kb_id == kb.id).limit(1)
    ).scalars().all()
    if not cases:
        raise AppError("测试集为空，请先导入 CSV 测试集", code=400, status_code=400)

    configs = (
        [item.model_dump() for item in payload.configs]
        if payload.configs
        else [dict(item) for item in DEFAULT_CONFIGS]
    )
    run = EvalRun(kb_id=kb.id, config={"configs": configs}, metrics={}, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    thread = threading.Thread(target=run_eval, args=(run.id,), daemon=True)
    thread.start()
    return ok(EvalRunOut.model_validate(run).model_dump())


@router.get("/runs")
def list_runs(
    kb_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    load_owned_kb(db, kb_id, current_user.id)
    runs = (
        db.execute(
            select(EvalRun).where(EvalRun.kb_id == kb_id).order_by(EvalRun.id.desc())
        )
        .scalars()
        .all()
    )
    return ok([EvalRunOut.model_validate(run).model_dump() for run in runs])


@router.get("/runs/{run_id}")
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = db.get(EvalRun, run_id)
    if run is None:
        raise AppError("评测记录不存在", code=404, status_code=404)
    load_owned_kb(db, run.kb_id, current_user.id)

    rows = db.execute(
        select(EvalResult, EvalCase)
        .join(EvalCase, EvalCase.id == EvalResult.case_id)
        .where(EvalResult.run_id == run_id)
        .order_by(EvalResult.id)
    ).all()
    results = []
    for result, case in rows:
        results.append(
            {
                "id": result.id,
                "case_id": result.case_id,
                "question": case.question,
                "expected_answer": case.expected_answer,
                "expected_doc": case.expected_doc,
                "expected_page": case.expected_page,
                "predicted_answer": result.predicted_answer,
                "retrieved_chunk_ids": result.retrieved_chunk_ids,
                "metrics": result.metrics,
                "latency_ms": result.latency_ms,
            }
        )

    detail = EvalRunDetail(
        id=run.id,
        kb_id=run.kb_id,
        status=run.status,
        config=run.config,
        metrics=run.metrics or {},
        created_at=run.created_at,
        results=results,
    )
    return ok(detail.model_dump())


def _format_metrics(metrics: dict) -> list[str]:
    return [
        f"{metrics.get('retrieval_hit_rate', 0):.2%}",
        f"{metrics.get('keyword_recall', 0):.2%}",
        f"{metrics.get('citation_hit_rate', 0):.2%}",
        f"{metrics.get('answer_accuracy', 0):.2%}",
        f"{metrics.get('p50_latency_ms', 0):.0f}",
        f"{metrics.get('p95_latency_ms', 0):.0f}",
        f"{metrics.get('avg_tokens', 0):.0f}",
    ]


def _render_report(run: EvalRun, kb: KnowledgeBase, rows: list[tuple[EvalResult, EvalCase]]) -> str:
    summaries = (run.metrics or {}).get("configs", [])
    lines: list[str] = [
        f"# 评测报告：{kb.name}",
        "",
        f"- 知识库：{kb.name}（ID {kb.id}）",
        f"- 用例数：{(run.metrics or {}).get('case_count', 0)}",
        f"- 状态：{run.status}",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 一、配置对比",
        "",
        "| 切分策略 | Rerank | 检索命中率 | 关键词召回 | 引用命中率 | 回答准确率 | P50(ms) | P95(ms) | 平均 Token |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for summary in summaries:
        metrics = summary.get("metrics", {})
        values = _format_metrics(metrics)
        lines.append(
            f"| {summary.get('strategy', '')} | {'开' if summary.get('rerank') else '关'} | "
            + " | ".join(values)
            + " |"
        )

    lines.extend(["", "## 二、Bad Case 列表", ""])
    if not rows:
        lines.append("暂无明细。")

    grouped: dict[str, list[tuple[EvalResult, EvalCase]]] = {}
    for result, case in rows:
        metrics = result.metrics or {}
        config = metrics.get("config") or {}
        key = f"{config.get('strategy', '')} / rerank={'on' if config.get('rerank') else 'off'}"
        grouped.setdefault(key, []).append((result, case))

    for key, items in grouped.items():
        lines.append(f"### {key}")
        lines.append("")
        bad_cases = 0
        for result, case in items:
            metrics = result.metrics or {}
            reasons: list[str] = []
            if metrics.get("error"):
                reasons.append(f"执行失败：{metrics['error']}")
            if metrics.get("retrieval_hit") is False:
                reasons.append("检索未命中")
            if metrics.get("citation_hit") == 0:
                reasons.append("引用未命中")
            if metrics.get("correct") is False:
                reasons.append("回答错误")
            if not reasons:
                continue
            bad_cases += 1
            answer = (result.predicted_answer or "").replace("\n", " ")
            lines.append(f"{bad_cases}. 问题：{case.question}")
            lines.append(f"   - 期望：{case.expected_answer}")
            lines.append(f"   - 实际：{answer[:300]}")
            lines.append(f"   - 命中：{'；'.join(reasons)}")
        if bad_cases == 0:
            lines.append("本组配置无明显 Bad Case。")
        lines.append("")

    return "\n".join(lines)


@router.get("/runs/{run_id}/export")
def export_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    run = db.get(EvalRun, run_id)
    if run is None:
        raise AppError("评测记录不存在", code=404, status_code=404)
    kb = load_owned_kb(db, run.kb_id, current_user.id)
    rows = db.execute(
        select(EvalResult, EvalCase)
        .join(EvalCase, EvalCase.id == EvalResult.case_id)
        .where(EvalResult.run_id == run_id)
        .order_by(EvalResult.id)
    ).all()
    report = _render_report(run, kb, list(rows))
    return Response(
        content=report,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="eval-run-{run_id}.md"'},
    )
