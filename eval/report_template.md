# 评测报告模板

> 由评测页面 `GET /api/v1/eval/runs/{run_id}/export` 生成，下面是导出文件的结构说明。
> 使用时把占位数据替换为真实跑分结果。

## 基本信息

| 项 | 值 |
| --- | --- |
| 知识库 | {kb_name}（ID {kb_id}） |
| 测试集 | eval/dataset.sample.csv（{case_count} 条） |
| 对话模型 | {llm_model} |
| Embedding | {embedding_model}（{embedding_dim} 维） |
| Rerank | {rerank_model} / {rerank_enabled} |
| 执行时间 | {created_at} |

## 一、6 组配置对比

| 切分策略 | Rerank | 检索命中率 | 关键词召回 | 引用命中率 | 回答准确率 | P50(ms) | P95(ms) | 平均 Token |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fixed | 关 | - | - | - | - | - | - | - |
| fixed | 开 | - | - | - | - | - | - | - |
| paragraph | 关 | - | - | - | - | - | - | - |
| paragraph | 开 | - | - | - | - | - | - | - |
| recursive | 关 | - | - | - | - | - | - | - |
| recursive | 开 | - | - | - | - | - | - | - |

指标口径见 README 与规格书 8.3 节：

- `retrieval_hit_rate`：top4 检索结果中命中 `expected_doc` 且页码相差 ≤1 的比例；
- `keyword_recall`：`expected_keywords` 在 top4 内容中出现的比例；
- `citation_hit_rate`：回答引用角标对应的切片属于期望文档的比例；
- `answer_accuracy`：LLM-as-judge 1-5 分，≥4 记为正确；judge 失败退化为关键词包含率 ≥0.6；
- `p50/p95_latency_ms`：端到端问答耗时；
- `avg_tokens`：prompt + completion token 平均值。

## 二、Bad Case 列表（按配置分组）

### {strategy} / rerank={on|off}

1. 问题：{question}
   - 期望：{expected_answer}
   - 实际：{predicted_answer}
   - 命中：检索未命中 / 引用未命中 / 回答错误

## 三、结论（人工填写）

- 哪种切分策略在本知识库上表现最好，为什么；
- Rerank 是否带来提升，代价是延迟增加多少；
- 后续优化方向（切片大小、提示词、语料补充等）。
