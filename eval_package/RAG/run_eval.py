#!/usr/bin/env python3
"""RAG 评测运行器（6 组配置 × 测试集）。

用法：
    python eval_package/RAG/run_eval.py \
      --base-url http://localhost:8000/api/v1 \
      --email eval_rag@example.com --password eval123456 \
      --top-k 4 --out eval_package/RAG/results [--limit 5]

依赖：httpx（后端 requirements 已包含）、标准库 csv/json/argparse。
判定口径与 judge 提示词严格按《01-RAG评测任务.md》第 4、5 节，不得修改。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

STRATEGIES = ("fixed", "paragraph", "recursive")
KB_PREFIX = "eval"

JUDGE_PROMPT = """你是严格的评分员。请根据【标准答案】判断【模型回答】是否正确。
规则：
1. 语义一致即算正确，不要求逐字相同。
2. 数字允许不同写法（如 600元 与 600 视为一致）。
3. 模型回答包含与标准答案矛盾的内容，视为错误。
只输出 JSON：{"score": 1-5, "reason": "一句话理由"}

【标准答案】
{expected_answer}

【模型回答】
{answer}"""

DETAIL_HEADER = [
    "idx",
    "category",
    "difficulty",
    "question",
    "expected_doc",
    "expected_page",
    "retrieval_hit",
    "keyword_recall",
    "citation_hit",
    "answer_score",
    "answer_correct",
    "refusal_correct",
    "latency_ms",
    "prompt_tokens",
    "completion_tokens",
    "answer",
    "retrieved",
]

SUMMARY_HEADER = [
    "config",
    "strategy",
    "rerank",
    "question_count",
    "retrieval_hit_rate",
    "keyword_recall_avg",
    "citation_hit_rate",
    "answer_accuracy",
    "refusal_correct_rate",
    "p50_latency_ms",
    "p95_latency_ms",
    "avg_cost",
    "judge_error_count",
]

REFUSAL_MARKERS = ("无法回答", "没有相关", "未提供", "无法确定")


# ------------------------------------------------------------------ 配置


def load_dotenv(path: Path) -> None:
    """读取项目根目录 .env（不覆盖已有环境变量）。"""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class JudgeConfig:
    base_url: str
    api_key: str
    model: str
    input_price: float = 0.0
    output_price: float = 0.0

    @classmethod
    def from_env(cls) -> "JudgeConfig":
        return cls(
            base_url=os.environ.get("LLM_BASE_URL", "").rstrip("/"),
            api_key=os.environ.get("LLM_API_KEY", ""),
            model=os.environ.get("LLM_MODEL", ""),
            input_price=float(os.environ.get("LLM_INPUT_PRICE_PER_1K", "0") or 0),
            output_price=float(os.environ.get("LLM_OUTPUT_PRICE_PER_1K", "0") or 0),
        )


# ------------------------------------------------------------------ 数据结构


@dataclass
class Question:
    idx: int
    question: str
    expected_answer: str
    expected_doc: str | None
    expected_page: int | None
    expected_keywords: list[str] = field(default_factory=list)
    category: str = ""
    difficulty: str = ""

    @property
    def is_out_of_doc(self) -> bool:
        if not self.expected_doc:
            return True
        return "外" in (self.category or "")


@dataclass
class Sample:
    question: Question
    strategy: str
    rerank: bool
    retrieval_hit: bool | None = None
    keyword_recall: float | None = None
    citation_hit: float | None = None
    answer_score: int | None = None
    answer_correct: int | None = None
    refusal_correct: int | None = None
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    answer: str = ""
    citations: list[dict] = field(default_factory=list)
    retrieved: list[dict] = field(default_factory=list)
    judge_reason: str = ""
    judge_error: bool = False
    error: str | None = None


# ------------------------------------------------------------------ 工具函数


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    data = sorted(values)
    if len(data) == 1:
        return float(data[0])
    pos = (len(data) - 1) * p / 100.0
    low, high = math.floor(pos), math.ceil(pos)
    if low == high:
        return float(data[low])
    return float(data[low] + (data[high] - data[low]) * (pos - low))


def normalize_key(name: str) -> str:
    return re.sub(r"[\s_\-（）()]", "", (name or "").strip().lower())


COLUMN_ALIASES = {
    "idx": ["idx", "id", "序号", "编号"],
    "category": ["category", "类别", "类型", "分类"],
    "difficulty": ["difficulty", "难度"],
    "question": ["question", "问题", "提问"],
    "expected_answer": ["expected_answer", "标准答案", "expected", "答案"],
    "expected_doc": ["expected_doc", "文档", "期望文档", "doc"],
    "expected_page": ["expected_page", "页码", "期望页码", "page"],
    "expected_keywords": ["expected_keywords", "关键词", "keywords", "期望关键词"],
}


def read_dataset(path: Path) -> list[Question]:
    if not path.is_file():
        raise SystemExit(f"测试集不存在：{path}")
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise SystemExit("测试集编码无法识别（尝试过 utf-8 / gb18030）")

    reader = csv.DictReader(text.splitlines())
    headers = reader.fieldnames or []
    mapping: dict[str, str] = {}
    for target, aliases in COLUMN_ALIASES.items():
        alias_set = {normalize_key(a) for a in aliases}
        for header in headers:
            if normalize_key(header) in alias_set:
                mapping[target] = header
                break

    for required in ("question", "expected_answer"):
        if required not in mapping:
            raise SystemExit(f"测试集缺少必需列：{required}（当前表头：{headers}）")

    questions: list[Question] = []
    for position, row in enumerate(reader, start=1):
        question = (row.get(mapping["question"]) or "").strip()
        answer = (row.get(mapping["expected_answer"]) or "").strip()
        if not question or not answer:
            continue
        page_raw = (row.get(mapping.get("expected_page", "")) or "").strip()
        try:
            page = int(page_raw) if page_raw else None
        except ValueError:
            page = None
        keywords_raw = (row.get(mapping.get("expected_keywords", "")) or "").strip()
        keywords = [k.strip() for k in re.split(r"[|｜]", keywords_raw) if k.strip()]
        idx_raw = (row.get(mapping.get("idx", "")) or "").strip()
        try:
            idx = int(idx_raw) if idx_raw else position
        except ValueError:
            idx = position
        questions.append(
            Question(
                idx=idx,
                question=question,
                expected_answer=answer,
                expected_doc=(row.get(mapping.get("expected_doc", "")) or "").strip() or None,
                expected_page=page,
                expected_keywords=keywords,
                category=(row.get(mapping.get("category", "")) or "").strip(),
                difficulty=(row.get(mapping.get("difficulty", "")) or "").strip(),
            )
        )
    if not questions:
        raise SystemExit("测试集为空或所有行都缺少问题/标准答案")
    return questions


# ------------------------------------------------------------------ API 客户端


class Api:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)
        self.token: str = ""

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def login_or_register(self, email: str, password: str) -> None:
        response = self.client.post(
            "/auth/register", json={"email": email, "password": password}
        )
        if response.status_code not in (200, 400):
            raise SystemExit(f"注册失败：{response.status_code} {response.text[:200]}")
        response = self.client.post("/auth/login", json={"email": email, "password": password})
        body = response.json()
        if body.get("code") != 0:
            raise SystemExit(f"登录失败：{body.get('message')}")
        self.token = body["data"]["access_token"]

    def list_kbs(self) -> list[dict]:
        body = self.client.get("/kb", headers=self._headers()).json()
        if body.get("code") != 0:
            raise SystemExit(f"读取知识库失败：{body.get('message')}")
        return body["data"]

    def ensure_kb(self, name: str, strategy: str) -> dict:
        for kb in self.list_kbs():
            if kb["name"] == name:
                if kb["chunk_strategy"] != strategy:
                    raise SystemExit(
                        f"知识库 {name} 已存在但切分策略为 {kb['chunk_strategy']}，"
                        f"与期望的 {strategy} 不一致，请先删除该库"
                    )
                return kb
        body = self.client.post(
            "/kb",
            json={"name": name, "description": f"评测用（{strategy}）", "chunk_strategy": strategy},
            headers=self._headers(),
        ).json()
        if body.get("code") != 0:
            raise SystemExit(f"创建知识库失败：{body.get('message')}")
        return body["data"]

    def list_documents(self, kb_id: int) -> list[dict]:
        body = self.client.get(f"/kb/{kb_id}/documents", headers=self._headers()).json()
        return body["data"]

    def upload(self, kb_id: int, path: Path) -> dict:
        with path.open("rb") as handle:
            body = self.client.post(
                f"/kb/{kb_id}/documents",
                files={"file": (path.name, handle, "application/octet-stream")},
                headers=self._headers(),
                timeout=120.0,
            ).json()
        if body.get("code") != 0:
            raise SystemExit(f"上传 {path.name} 失败：{body.get('message')}")
        return body["data"]

    def wait_ready(self, kb_id: int, expected_files: list[str], timeout: float = 900.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            documents = self.list_documents(kb_id)
            by_name = {doc["filename"]: doc for doc in documents}
            failed = [doc for doc in documents if doc["status"] == "failed"]
            if failed:
                detail = "; ".join(f"{d['filename']}: {d['error_message']}" for d in failed)
                raise SystemExit(f"文档索引失败，终止评测：{detail}")
            if all(by_name.get(name, {}).get("status") == "ready" for name in expected_files):
                return
            time.sleep(2.0)
        raise SystemExit(f"等待索引超时（>{timeout:.0f}s），知识库 {kb_id}")

    def search(self, kb_id: int, query: str, top_k: int, rerank: bool) -> dict:
        response = self.client.get(
            "/retrieval/search",
            params={"kb_id": kb_id, "query": query, "top_k": top_k, "rerank": str(rerank).lower()},
            headers=self._headers(),
            timeout=120.0,
        )
        body = response.json()
        if body.get("code") != 0:
            raise RuntimeError(f"检索失败：{body.get('message')}")
        return body["data"]

    def chat(self, kb_id: int, question: str, rerank: bool, timeout: float) -> dict:
        payload = {"kb_id": kb_id, "question": question, "rerank": rerank}
        started = time.perf_counter()
        answer_parts: list[str] = []
        citations: list[dict] = []
        done: dict | None = None
        error: str | None = None

        with self.client.stream(
            "POST",
            "/chat/stream",
            json=payload,
            headers=self._headers(),
            timeout=timeout,
        ) as response:
            if response.status_code != 200:
                raise RuntimeError(f"问答接口返回 {response.status_code}")
            buffer = ""
            for chunk in response.iter_text():
                buffer += chunk
                while "\n\n" in buffer:
                    block, buffer = buffer.split("\n\n", 1)
                    if not block.strip():
                        continue
                    event = "message"
                    data_lines: list[str] = []
                    for line in block.split("\n"):
                        if line.startswith("event:"):
                            event = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].strip())
                    if not data_lines:
                        continue
                    try:
                        payload_obj = json.loads("\n".join(data_lines))
                    except json.JSONDecodeError:
                        continue
                    if event == "delta":
                        answer_parts.append(payload_obj.get("text", ""))
                    elif event == "citations":
                        citations = payload_obj.get("citations") or []
                    elif event == "done":
                        done = payload_obj
                    elif event == "error":
                        error = str(payload_obj.get("message", "模型调用失败"))

        elapsed = int((time.perf_counter() - started) * 1000)
        if error:
            raise RuntimeError(error)
        if done is None:
            raise RuntimeError("未收到 done 事件")
        usage = done.get("usage") or {}
        return {
            "answer": "".join(answer_parts),
            "citations": citations,
            "retrieved": done.get("retrieved") or [],
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "latency_ms": elapsed,
        }


# ------------------------------------------------------------------ 判定


def retrieval_hit(results: list[dict], expected_doc: str | None, expected_page: int | None) -> bool | None:
    if not expected_doc:
        return None
    for item in results:
        if item.get("filename") != expected_doc:
            continue
        if expected_page is None or item.get("page_no") is None:
            return True
        if abs(int(item["page_no"]) - expected_page) <= 1:
            return True
    return False


def keyword_recall(keywords: list[str], results: list[dict]) -> float | None:
    if not keywords:
        return None
    merged = "\n".join(item.get("content", "") for item in results)
    hit = sum(1 for keyword in keywords if keyword in merged)
    return hit / len(keywords)


def citation_hit(citations: list[dict], expected_doc: str | None) -> float | None:
    if not expected_doc:
        return None
    if not citations:
        return 0.0
    hit = sum(1 for item in citations if item.get("filename") == expected_doc)
    return hit / len(citations)


def cited_citations(answer: str, candidates: list[dict]) -> list[dict]:
    """只保留回答正文里真正出现过的 [n] 对应的引用（与前端展示口径一致）。"""
    indexes = {int(match) for match in re.findall(r"\[(\d{1,3})\]", answer or "")}
    return [item for item in candidates if int(item.get("index", 0)) in indexes]


def is_refusal(answer: str) -> bool:
    return any(marker in (answer or "") for marker in REFUSAL_MARKERS)


def refusal_correct(question: Question, answer: str, citations: list[dict]) -> int | None:
    if not question.is_out_of_doc:
        return None
    return 1 if is_refusal(answer) and not citations else 0


class Judge:
    def __init__(self, config: JudgeConfig) -> None:
        self.config = config
        self.client = httpx.Client(timeout=60.0)

    @property
    def configured(self) -> bool:
        return bool(self.config.base_url and self.config.api_key and self.config.model)

    def score(self, expected: str, answer: str) -> tuple[int | None, str, bool]:
        """返回 (score, reason, judge_error)。"""
        if not self.configured:
            return None, "judge 未配置（缺 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL）", True
        prompt = JUDGE_PROMPT.replace("{expected_answer}", expected).replace("{answer}", answer)
        payload = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 200,
            "stream": False,
        }
        for attempt in range(2):
            try:
                response = self.client.post(
                    f"{self.config.base_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {self.config.api_key}"},
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                match = re.search(r"\{.*\}", content or "", re.S)
                if not match:
                    raise ValueError("输出中没有 JSON")
                parsed = json.loads(match.group(0))
                score = int(float(parsed["score"]))
                return max(1, min(5, score)), str(parsed.get("reason", "")), False
            except Exception as exc:  # 解析或网络失败都重试一次
                if attempt == 1:
                    return None, str(exc)[:200], True
                time.sleep(1.0)
        return None, "judge 失败", True


# ------------------------------------------------------------------ 单题执行


def run_sample(
    api: Api,
    judge: Judge,
    question: Question,
    kb_id: int,
    strategy: str,
    rerank: bool,
    top_k: int,
    question_timeout: float,
) -> Sample:
    sample = Sample(question=question, strategy=strategy, rerank=rerank)

    def attempt() -> None:
        search = api.search(kb_id, question.question, top_k, rerank)
        results = search.get("results") or []
        sample.retrieval_hit = retrieval_hit(results, question.expected_doc, question.expected_page)
        sample.keyword_recall = keyword_recall(question.expected_keywords, results)
        sample.retrieved = results

        chat = api.chat(kb_id, question.question, rerank, question_timeout)
        sample.answer = chat["answer"]
        sample.citations = cited_citations(chat["answer"], chat["citations"])
        sample.prompt_tokens = chat["prompt_tokens"]
        sample.completion_tokens = chat["completion_tokens"]
        sample.latency_ms = chat["latency_ms"]
        sample.citation_hit = citation_hit(sample.citations, question.expected_doc)
        sample.refusal_correct = refusal_correct(question, chat["answer"], sample.citations)

        score, reason, judge_error = judge.score(question.expected_answer, chat["answer"])
        sample.answer_score = score
        sample.judge_error = judge_error
        if judge_error:
            if question.is_out_of_doc:
                sample.answer_correct = sample.refusal_correct
            elif sample.keyword_recall is None:
                sample.answer_correct = 0
            else:
                sample.answer_correct = 1 if sample.keyword_recall >= 0.6 else 0
        else:
            sample.answer_correct = 1 if (score or 0) >= 4 else 0
        sample.judge_reason = reason

    try:
        attempt()
    except Exception as exc:
        time.sleep(1.0)
        try:
            attempt()
        except Exception as second:
            sample.error = f"{exc} | 重试失败：{second}"
            sample.answer_correct = 0
            sample.judge_error = True
    return sample


# ------------------------------------------------------------------ 汇总与报告


def summarize(config_name: str, samples: list[Sample]) -> dict:
    def values(key: str) -> list[float]:
        out: list[float] = []
        for sample in samples:
            value = getattr(sample, key)
            if value is None:
                continue
            out.append(float(value))
        return out

    def mean(items: list[float]) -> float:
        return sum(items) / len(items) if items else 0.0

    def rate(key: str) -> float | None:
        """没有适用样本时返回 None（报告里显示 —，避免误读为 0%）。"""
        items = values(key)
        if not items:
            return None
        return round(mean(items), 4)

    latencies = [float(s.latency_ms) for s in samples]
    costs = [
        s.prompt_tokens / 1000 * PRICE_IN + s.completion_tokens / 1000 * PRICE_OUT for s in samples
    ]
    return {
        "config": config_name,
        "strategy": samples[0].strategy if samples else "",
        "rerank": "on" if samples and samples[0].rerank else "off",
        "question_count": len(samples),
        "retrieval_hit_rate": rate("retrieval_hit"),
        "keyword_recall_avg": rate("keyword_recall"),
        "citation_hit_rate": rate("citation_hit"),
        "answer_accuracy": rate("answer_correct"),
        "refusal_correct_rate": rate("refusal_correct"),
        "p50_latency_ms": round(percentile(latencies, 50), 1),
        "p95_latency_ms": round(percentile(latencies, 95), 1),
        "avg_cost": round(mean(costs), 6),
        "judge_error_count": sum(1 for s in samples if s.judge_error),
    }


def attribute(sample: Sample) -> str:
    if sample.error:
        return "生成错"
    if sample.question.is_out_of_doc:
        return "生成错"
    if sample.retrieval_hit is False:
        return "未召回" if (sample.keyword_recall or 0) < 0.5 else "召回错"
    if sample.answer_correct == 0 and is_refusal(sample.answer):
        return "过度拒答"
    if sample.citation_hit is not None and sample.citation_hit < 1:
        return "引用错"
    return "生成错"


def write_detail(path: Path, samples: list[Sample]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DETAIL_HEADER)
        writer.writeheader()
        for sample in samples:
            writer.writerow(
                {
                    "idx": sample.question.idx,
                    "category": sample.question.category,
                    "difficulty": sample.question.difficulty,
                    "question": sample.question.question,
                    "expected_doc": sample.question.expected_doc or "",
                    "expected_page": sample.question.expected_page or "",
                    "retrieval_hit": "" if sample.retrieval_hit is None else int(sample.retrieval_hit),
                    "keyword_recall": "" if sample.keyword_recall is None else round(sample.keyword_recall, 4),
                    "citation_hit": "" if sample.citation_hit is None else round(sample.citation_hit, 4),
                    "answer_score": "" if sample.answer_score is None else sample.answer_score,
                    "answer_correct": sample.answer_correct,
                    "refusal_correct": "" if sample.refusal_correct is None else sample.refusal_correct,
                    "latency_ms": sample.latency_ms,
                    "prompt_tokens": sample.prompt_tokens,
                    "completion_tokens": sample.completion_tokens,
                    "answer": (sample.answer or sample.error or "").replace("\n", " "),
                    "retrieved": json.dumps(
                        [
                            {
                                "filename": item.get("filename"),
                                "page_no": item.get("page_no"),
                                "score": item.get("score"),
                                "chunk_id": item.get("chunk_id"),
                            }
                            for item in sample.retrieved
                        ],
                        ensure_ascii=False,
                    ),
                }
            )


def write_report(
    path: Path,
    summaries: list[dict],
    samples: list[Sample],
    env: dict[str, Any],
) -> None:
    def pct(value: float | None) -> str:
        return "—" if value is None else f"{value:.1%}"

    lines: list[str] = [
        "# RAG 检索配置评测报告",
        "",
        "## 一、评测环境",
        "",
        f"- 对话模型：`{env['llm_model']}`（temperature=0，judge 同模型）",
        f"- Embedding：`{env['embedding_model']}`",
        f"- Rerank：`{env['rerank_model']}`（按配置开关）",
        f"- 知识库文档：{env['documents']}",
        f"- 题目数：{env['question_count']}（top_k={env['top_k']}）",
        f"- 执行时间：{env['started_at']} ~ {env['finished_at']}",
        f"- 成本口径：输入 {env['price_in']} 元/千 token，输出 {env['price_out']} 元/千 token",
        "",
        "## 二、6 组配置对比",
        "",
        "| 配置 | 切分 | Rerank | 检索命中率 | 关键词召回 | 引用命中 | 答案准确率 | 拒答正确率 | P95 延迟 | 单次成本 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in summaries:
        lines.append(
            f"| {row['config']} | {row['strategy']} | {'开' if row['rerank'] == 'on' else '关'} | "
            f"{pct(row['retrieval_hit_rate'])} | {pct(row['keyword_recall_avg'])} | "
            f"{pct(row['citation_hit_rate'])} | {pct(row['answer_accuracy'])} | "
            f"{pct(row['refusal_correct_rate'])} | {row['p95_latency_ms']:.0f} ms | "
            f"{row['avg_cost']:.4f} 元 |"
        )

    judge_errors = sum(row["judge_error_count"] for row in summaries)
    lines.extend(["", "## 三、结论", ""])
    if summaries:
        best = max(
            summaries,
            key=lambda r: (r["answer_accuracy"] or 0, r["retrieval_hit_rate"] or 0),
        )
        worst = min(
            summaries,
            key=lambda r: (r["answer_accuracy"] or 0, r["retrieval_hit_rate"] or 0),
        )
        lines.append(
            f"- 最优配置：**{best['config']}**（答案准确率 {pct(best['answer_accuracy'])}，"
            f"检索命中率 {pct(best['retrieval_hit_rate'])}，P95 {best['p95_latency_ms']:.0f} ms）。"
        )
        lines.append(
            f"- 最差配置：**{worst['config']}**（答案准确率 {pct(worst['answer_accuracy'])}，"
            f"检索命中率 {pct(worst['retrieval_hit_rate'])}）。"
        )
        delta = (best["answer_accuracy"] or 0) - (worst["answer_accuracy"] or 0)
        lines.append(
            f"- 准确率提升：{delta * 100:.1f} 个百分点；"
            f"延迟代价：{best['p95_latency_ms'] - worst['p95_latency_ms']:.0f} ms（P95）。"
        )
        if best["refusal_correct_rate"] is None:
            lines.append("- 拒答正确率：本轮没有文档外题目，该项不计算（显示为 —）。")
        if judge_errors:
            lines.append(
                f"- 注意：有 {judge_errors} 条 judge 调用失败，已按 keyword_recall≥0.6 兜底，"
                "这些题的答案准确率需人工复核。"
            )
    lines.append("")

    failures = [
        sample
        for sample in samples
        if sample.error
        or sample.answer_correct == 0
        or sample.retrieval_hit is False
        or (sample.question.is_out_of_doc and sample.refusal_correct == 0)
    ][:10]
    lines.extend(["## 四、失败案例（前 10 条）", ""])
    if not failures:
        lines.append("本轮没有失败案例。")
    else:
        lines.extend(
            [
                "| 配置 | 问题 | 期望 | 实际 | 归因 |",
                "|---|---|---|---|---|",
            ]
        )
        for sample in failures:
            actual = (sample.answer or sample.error or "").replace("|", "／").replace("\n", " ")
            expected = sample.question.expected_answer.replace("|", "／").replace("\n", " ")
            question = sample.question.question.replace("|", "／")
            config = f"{sample.strategy}+{'on' if sample.rerank else 'off'}"
            lines.append(f"| {config} | {question} | {expected} | {actual[:120]} | {attribute(sample)} |")
    lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


# ------------------------------------------------------------------ 主流程

PRICE_IN = 0.0
PRICE_OUT = 0.0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="RAG 6 组配置评测运行器")
    parser.add_argument("--base-url", default="http://localhost:8000/api/v1")
    parser.add_argument("--email", default="eval_rag@example.com")
    parser.add_argument("--password", default="eval123456")
    parser.add_argument("--top-k", type=int, default=4)
    parser.add_argument("--out", default="eval_package/RAG/results")
    parser.add_argument("--dataset", default="eval_package/RAG/测试集-40题.csv")
    parser.add_argument("--pdf-dir", default="data/eval_corpus")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题，0 表示全量")
    parser.add_argument("--sleep", type=float, default=0.5, help="每题之间的间隔秒数")
    parser.add_argument("--question-timeout", type=float, default=120.0)
    parser.add_argument("--env-file", default=".env")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    global PRICE_IN, PRICE_OUT

    args = parse_args(argv)
    load_dotenv(Path(args.env_file))
    judge_config = JudgeConfig.from_env()
    PRICE_IN, PRICE_OUT = judge_config.input_price, judge_config.output_price
    if PRICE_IN == 0 and PRICE_OUT == 0:
        print("[提示] 未配置 LLM_INPUT_PRICE_PER_1K / LLM_OUTPUT_PRICE_PER_1K，成本记为 0")

    dataset_path = Path(args.dataset)
    pdf_dir = Path(args.pdf_dir)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    questions = read_dataset(dataset_path)
    if args.limit and args.limit > 0:
        questions = questions[: args.limit]
    print(f"题目数：{len(questions)}（数据集 {dataset_path}）")

    pdfs = sorted(pdf_dir.glob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"未找到语料 PDF：{pdf_dir}（请先准备 data/eval_corpus）")
    print(f"语料：{[p.name for p in pdfs]}")

    api = Api(args.base_url, timeout=60.0)
    api.login_or_register(args.email, args.password)
    judge = Judge(judge_config)
    if not judge.configured:
        print("[警告] 未配置 LLM 密钥，judge 将全部失败并退化为关键词兜底")

    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    started = time.time()

    summaries: list[dict] = []
    all_samples: list[Sample] = []

    for strategy in STRATEGIES:
        kb_name = f"{KB_PREFIX}_{strategy}"
        kb = api.ensure_kb(kb_name, strategy)
        kb_id = kb["id"]

        existing = {doc["filename"]: doc for doc in api.list_documents(kb_id)}
        for pdf in pdfs:
            if pdf.name not in existing:
                print(f"[{kb_name}] 上传 {pdf.name}")
                api.upload(kb_id, pdf)
        api.wait_ready(kb_id, [p.name for p in pdfs])
        print(f"[{kb_name}] 索引完成（{len(api.list_documents(kb_id))} 篇）")

        for rerank in (False, True):
            config_name = f"{strategy}+{'on' if rerank else 'off'}"
            print(f"\n=== 配置 {config_name} ===")
            api.wait_ready(kb_id, [p.name for p in pdfs])
            samples: list[Sample] = []
            for position, question in enumerate(questions, start=1):
                sample = run_sample(
                    api,
                    judge,
                    question,
                    kb_id,
                    strategy,
                    rerank,
                    args.top_k,
                    args.question_timeout,
                )
                samples.append(sample)
                flag = "OK" if sample.answer_correct else "FAIL"
                print(
                    f"  [{position}/{len(questions)}] {flag} hit={sample.retrieval_hit} "
                    f"recall={sample.keyword_recall} score={sample.answer_score} "
                    f"{sample.latency_ms}ms {question.question[:24]}"
                )
                time.sleep(args.sleep)

            detail_path = out_dir / f"{strategy}_rerank-{'on' if rerank else 'off'}.csv"
            write_detail(detail_path, samples)
            summaries.append(summarize(config_name, samples))
            all_samples.extend(samples)
            print(f"  明细已写入 {detail_path}")

    summary_path = out_dir / "summary.csv"
    with summary_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_HEADER)
        writer.writeheader()
        writer.writerows(summaries)

    env = {
        "llm_model": judge_config.model or "未知",
        "embedding_model": os.environ.get("EMBEDDING_MODEL", "未知"),
        "rerank_model": os.environ.get("RERANK_MODEL", "未知"),
        "documents": f"{len(pdfs)} 份 PDF：" + "、".join(p.name for p in pdfs),
        "question_count": len(questions),
        "top_k": args.top_k,
        "started_at": started_at,
        "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "price_in": PRICE_IN,
        "price_out": PRICE_OUT,
    }
    report_path = out_dir / "report.md"
    write_report(report_path, summaries, all_samples, env)

    print(f"\n完成，耗时 {time.time() - started:.0f}s")
    print(f"summary: {summary_path}")
    print(f"report : {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
