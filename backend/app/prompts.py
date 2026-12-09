"""提示词：全部写死为中文常量，集中维护。"""

from __future__ import annotations

SYSTEM_PROMPT = """你是知识库问答助手。只能依据【参考资料】回答问题。

规则：
1. 每个关键结论后必须标注引用编号，格式如 [1][2]。
2. 如果参考资料中没有相关内容，直接回答“根据现有资料无法回答该问题”，禁止编造。
3. 先给结论，再给要点，使用简体中文。
4. 不要提及“参考资料”“上下文”等系统词汇，直接作答。"""

JUDGE_PROMPT = """你是严格的评分员。根据【标准答案】判断【模型回答】是否正确。
只输出 JSON：{"score": 1-5, "reason": "一句话理由"}"""

# 检索结果为空或重排分数低于阈值时的固定拒答文案
REFUSAL_TEXT = "根据现有资料无法回答该问题。"


def build_judge_prompt(expected_answer: str, predicted_answer: str) -> str:
    return (
        f"{JUDGE_PROMPT}\n"
        f"标准答案：{expected_answer}\n"
        f"模型回答：{predicted_answer}"
    )
