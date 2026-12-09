# RAG 智能知识库问答系统 · 开发规格书

> 本文档用于交给 AI 编码代理（opencode）从零生成可运行项目。
> 建议用法：将本文件放到新建的项目目录下，对 opencode 说：
> **“阅读 RAG知识库问答系统-开发规格书.md，从 M0 开始按里程碑实现。每个里程碑完成后运行测试并对照验收标准自查，通过后进入下一个里程碑。不要实现规格范围外的功能。”**

---

## 0. 执行约束（必须遵守）

1. **按里程碑顺序实现**：M0 → M6，每个里程碑必须可运行、可验证。
2. **禁止使用 LangChain / LlamaIndex / Flowise** 等封装框架，核心链路全部手写，便于理解与面试讲解。
3. 所有第三方密钥只通过环境变量读取，**禁止硬编码**。
4. 代码注释、文档、界面文案统一使用**简体中文**；后端必须写类型注解。
5. 不要引入规格中未列出的框架或技术（例如不要自行加 Celery、Kafka、Kubernetes）。
6. 不要过度抽象：一个功能只需要一层实现，不做“未来可能用到”的扩展。
7. 每个里程碑结束必须能通过 `docker compose up` 或本地命令启动，并在 README 中记录验证方式。

---

## 1. 项目目标

构建一个 **RAG（检索增强生成）知识库问答系统**：用户上传文档，系统解析入库；用户提问时，系统先检索相关片段，再让大模型基于片段作答，并给出引用出处；同时提供评测模块，量化对比不同检索配置的效果。

### 核心用户流程

```
注册/登录 → 创建知识库 → 上传文档 → 等待解析入库
        → 提问 → 流式回答 + 引用角标 → 继续追问
        → 打开评测页 → 一键对比 6 种配置 → 查看指标报表
```

---

## 2. 技术栈（锁定，不要替换）

| 层 | 技术 | 说明 |
|---|---|---|
| 后端 | Python 3.11 + FastAPI + Uvicorn | 同步 SQLAlchemy，避免异步复杂度 |
| ORM/驱动 | SQLAlchemy 2.0 + psycopg[binary] | 同步会话 |
| 数据库 | PostgreSQL 16 + pgvector | 向量检索 |
| 文档解析 | pypdf、python-docx、markdown | PDF / DOCX / MD / TXT |
| 中文处理 | jieba + rank-bm25 | 关键词检索（BM25） |
| 模型调用 | httpx | 直接调 OpenAI 兼容接口（LLM / Embedding / Rerank） |
| 鉴权 | PyJWT + passlib[bcrypt] | JWT |
| 前端 | React 18 + Vite 5 + TypeScript + React Router + TailwindCSS | 不引入 UI 组件库 |
| 图表 | react-markdown + 轻量自定义样式 | 回答渲染 |
| 测试 | pytest | 只测核心纯函数 |
| 部署 | Docker Compose + Nginx | 一键启动 |

**模型服务**：全部走 OpenAI 兼容协议，通过环境变量配置。
- 对话模型：默认 DeepSeek（`https://api.deepseek.com/v1`，`deepseek-chat`）
- Embedding：默认硅基流动（`https://api.siliconflow.cn/v1`，`BAAI/bge-m3`，1024 维）
- Rerank：默认硅基流动（`BAAI/bge-reranker-v2-m3`）

> 没有密钥时，系统仍要能启动，但上传/问答接口返回明确的错误提示“未配置模型服务密钥”。

---

## 3. 目录结构

```
rag-assistant/
├─ docker-compose.yml
├─ .env.example
├─ README.md
├─ db/
│  └─ init.sql
├─ backend/
│  ├─ Dockerfile
│  ├─ requirements.txt
│  ├─ app/
│  │  ├─ main.py
│  │  ├─ config.py
│  │  ├─ db.py
│  │  ├─ models.py
│  │  ├─ schemas.py
│  │  ├─ deps.py
│  │  ├─ prompts.py
│  │  ├─ api/
│  │  │  ├─ auth.py
│  │  │  ├─ kb.py
│  │  │  ├─ documents.py
│  │  │  ├─ chat.py
│  │  │  ├─ sessions.py
│  │  │  └─ eval.py
│  │  └─ services/
│  │     ├─ parser.py
│  │     ├─ chunker.py
│  │     ├─ embedding.py
│  │     ├─ retrieval.py
│  │     ├─ rerank.py
│  │     ├─ generator.py
│  │     └─ evaluator.py
│  └─ tests/
│     ├─ test_chunker.py
│     ├─ test_rrf.py
│     └─ test_citation.py
├─ frontend/
│  ├─ Dockerfile
│  ├─ nginx.conf
│  ├─ package.json
│  ├─ vite.config.ts
│  ├─ index.html
│  └─ src/
│     ├─ main.tsx
│     ├─ App.tsx
│     ├─ api.ts
│     ├─ types.ts
│     ├─ components/
│     │  ├─ Layout.tsx
│     │  ├─ MessageBubble.tsx
│     │  ├─ CitationPanel.tsx
│     │  └─ UploadBox.tsx
│     └─ pages/
│        ├─ Login.tsx
│        ├─ KbList.tsx
│        ├─ KbDetail.tsx
│        ├─ Chat.tsx
│        └─ Eval.tsx
└─ eval/
   ├─ dataset.sample.csv
   └─ report_template.md
```

---

## 4. 环境变量（.env.example）

```env
# 数据库
POSTGRES_USER=rag
POSTGRES_PASSWORD=rag123
POSTGRES_DB=rag
DATABASE_URL=postgresql+psycopg://rag:rag123@db:5432/rag

# 鉴权
JWT_SECRET=please-change-this-secret
JWT_EXPIRE_MINUTES=10080

# 上传
UPLOAD_DIR=/data/uploads
MAX_UPLOAD_MB=50

# 对话模型（OpenAI 兼容）
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=
LLM_MODEL=deepseek-chat
LLM_TEMPERATURE=0.2
LLM_MAX_TOKENS=1024
LLM_TIMEOUT=60

# Embedding（OpenAI 兼容）
EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1
EMBEDDING_API_KEY=
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_DIM=1024
EMBEDDING_BATCH=16

# Rerank
RERANK_ENABLED=true
RERANK_BASE_URL=https://api.siliconflow.cn/v1
RERANK_API_KEY=
RERANK_MODEL=BAAI/bge-reranker-v2-m3

# 检索参数
VECTOR_TOP_K=20
BM25_TOP_K=20
RRF_K=60
RERANK_TOP_N=4
```

---

## 5. 数据库设计（db/init.sql）

> 由 PostgreSQL 容器启动时自动执行。向量维度固定 1024（bge-m3）。

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE users (
    id            BIGSERIAL PRIMARY KEY,
    email         VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE knowledge_bases (
    id             BIGSERIAL PRIMARY KEY,
    user_id        BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name           VARCHAR(100) NOT NULL,
    description    TEXT,
    chunk_strategy VARCHAR(20) NOT NULL DEFAULT 'recursive',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE documents (
    id            BIGSERIAL PRIMARY KEY,
    kb_id         BIGINT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    filename      VARCHAR(255) NOT NULL,
    file_path     VARCHAR(500) NOT NULL,
    file_type     VARCHAR(20) NOT NULL,
    file_size     BIGINT NOT NULL,
    page_count    INT,
    status        VARCHAR(20) NOT NULL DEFAULT 'pending',
    error_message TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    id           BIGSERIAL PRIMARY KEY,
    kb_id        BIGINT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    document_id  BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index  INT NOT NULL,
    page_no      INT,
    content      TEXT NOT NULL,
    char_count   INT NOT NULL,
    meta         JSONB NOT NULL DEFAULT '{}',
    embedding    vector(1024),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_chunks_kb ON chunks (kb_id);
CREATE INDEX idx_chunks_doc ON chunks (document_id);
CREATE INDEX idx_chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE chat_sessions (
    id         BIGSERIAL PRIMARY KEY,
    kb_id      BIGINT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      VARCHAR(200) NOT NULL DEFAULT '新会话',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE messages (
    id             BIGSERIAL PRIMARY KEY,
    session_id     BIGINT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role           VARCHAR(20) NOT NULL,
    content        TEXT NOT NULL,
    citations      JSONB NOT NULL DEFAULT '[]',
    prompt_tokens  INT DEFAULT 0,
    completion_tokens INT DEFAULT 0,
    latency_ms     INT DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_messages_session ON messages (session_id);

CREATE TABLE eval_cases (
    id                BIGSERIAL PRIMARY KEY,
    kb_id             BIGINT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    question          TEXT NOT NULL,
    expected_answer   TEXT NOT NULL,
    expected_doc      VARCHAR(255),
    expected_page     INT,
    expected_keywords TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE eval_runs (
    id         BIGSERIAL PRIMARY KEY,
    kb_id      BIGINT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    config     JSONB NOT NULL,
    metrics    JSONB NOT NULL DEFAULT '{}',
    status     VARCHAR(20) NOT NULL DEFAULT 'running',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE eval_results (
    id                  BIGSERIAL PRIMARY KEY,
    run_id              BIGINT NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    case_id             BIGINT NOT NULL REFERENCES eval_cases(id) ON DELETE CASCADE,
    predicted_answer    TEXT,
    retrieved_chunk_ids JSONB NOT NULL DEFAULT '[]',
    metrics             JSONB NOT NULL DEFAULT '{}',
    latency_ms          INT DEFAULT 0
);
```

**状态取值**：`documents.status` ∈ `pending | parsing | indexing | ready | failed`。

---

## 6. 后端接口

统一前缀 `/api/v1`，统一返回格式：

```json
{ "code": 0, "message": "ok", "data": {} }
```

错误时 `code` 非 0，`message` 为中文提示。HTTP 状态码同时正确返回（400/401/404/500）。

### 6.1 鉴权

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/auth/register` | 注册，body: `{email, password}` |
| POST | `/auth/login` | 登录，返回 `{access_token, token_type}` |
| GET | `/auth/me` | 当前用户信息（需 Bearer Token） |

### 6.2 知识库

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/kb` | 创建知识库 `{name, description?, chunk_strategy?}` |
| GET | `/kb` | 当前用户的知识库列表 |
| GET | `/kb/{kb_id}` | 知识库详情（含文档数、chunk 数） |
| DELETE | `/kb/{kb_id}` | 删除知识库（级联删除文档与切片） |

### 6.3 文档

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/kb/{kb_id}/documents` | 上传文档（multipart，字段名 `file`） |
| GET | `/kb/{kb_id}/documents` | 文档列表（含状态） |
| GET | `/documents/{doc_id}` | 单个文档状态（前端轮询用） |
| DELETE | `/documents/{doc_id}` | 删除文档及其切片 |
| GET | `/documents/{doc_id}/chunks` | 查看切片（含页码、内容、字符数） |

上传后**立即返回**（status=pending），解析与向量化在后台线程中异步执行，前端每 2 秒轮询状态。

### 6.4 问答（SSE）

`POST /chat/stream`

请求体：

```json
{ "kb_id": 1, "session_id": 3, "question": "报销流程是什么？" }
```

`session_id` 可为空，为空时自动创建会话。

响应 `Content-Type: text/event-stream`，事件顺序固定：

```
event: citations
data: {"citations":[{"index":1,"chunk_id":42,"document_id":3,"filename":"员工手册.pdf","page_no":5,"content":"..."}]}

event: delta
data: {"text":"根据"}

event: delta
data: {"text":"员工手册..."}

event: done
data: {"message_id":12,"usage":{"prompt_tokens":1200,"completion_tokens":180},"latency_ms":1832}
```

- `citations` 只在开头发一次；
- `delta` 为增量文本；
- 生成结束后把助手消息（含 citations、token、耗时）写入 `messages`；
- 模型未配置或调用失败时，发送 `event: error` 并结束，前端展示具体原因。

### 6.5 会话

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/sessions?kb_id=1` | 会话列表 |
| GET | `/sessions/{session_id}/messages` | 会话历史消息 |
| DELETE | `/sessions/{session_id}` | 删除会话 |

### 6.6 评测

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/eval/cases/import` | 上传 CSV 测试集（multipart） |
| GET | `/eval/cases?kb_id=1` | 测试用例列表 |
| POST | `/eval/run` | 启动评测 `{kb_id, configs?: [...]}`，默认跑 6 组配置 |
| GET | `/eval/runs?kb_id=1` | 评测记录列表 |
| GET | `/eval/runs/{run_id}` | 单次评测结果（含逐条明细与汇总指标） |
| GET | `/eval/runs/{run_id}/export` | 导出 Markdown 报表 |

---

## 7. 核心实现要求

### 7.1 文档解析（services/parser.py）

统一输出结构：

```python
@dataclass
class ParsedPage:
    page_no: int
    text: str

@dataclass
class ParsedDocument:
    pages: list[ParsedPage]
```

- **PDF**：`pypdf.PdfReader`，逐页提取文本；空页跳过。
- **DOCX**：`python-docx`，按段落拼接，页号统一为 1。
- **MD / TXT**：直接读取，按 `\n\n` 分段，页号统一为 1。
- 文本清洗：
  - 统一换行符为 `\n`
  - 合并连续 3 个以上空行为 1 个
  - 去掉行首行尾空白
  - 连续 2 个以上空格合并为 1 个
  - 过滤纯空白段落
- 超过 `MAX_UPLOAD_MB` 直接拒绝；不支持的扩展名返回中文错误。

### 7.2 切分策略（services/chunker.py）

定义统一接口：

```python
def chunk_pages(pages: list[ParsedPage], strategy: str, chunk_size: int = 600, overlap: int = 80) -> list[ChunkDraft]
```

`ChunkDraft` 字段：`chunk_index, page_no, content, meta`。

三种策略：

1. **fixed**：按固定字符数切分，块大小 500，重叠 50。避免在句中截断，尽量在最近的 `。！？\n` 处断开。
2. **paragraph**：按 `\n\n` 分段，累积到不超过 800 字符成块；单段超长则回退到 fixed 逻辑。
3. **recursive**（默认）：按分隔符优先级 `["\n\n", "\n", "。", "！", "？", "；"]` 递归切分，合并到 600 字符，相邻块重叠 80 字符。

要求：
- 每块 `char_count` 必填；
- 块内不得只剩标点；
- 单块最小 50 字符，过短的块向后合并；
- 同一文档内 `chunk_index` 从 0 连续递增。

### 7.3 Embedding 与入库（services/embedding.py）

- 调用 `POST {EMBEDDING_BASE_URL}/embeddings`，请求体 `{model, input: [文本列表]}`，OpenAI 兼容格式。
- 按 `EMBEDDING_BATCH` 分批，失败重试 2 次（指数退避 1s、2s）。
- 返回向量必须校验长度等于 `EMBEDDING_DIM`，否则报错。
- 入库时向量以 `pgvector` 参数写入（`numpy` 转字符串 `'[0.1,0.2,...]'`）。
- 后台任务流程：
  ```
  更新 status=parsing → 解析 → 切分 → 更新 status=indexing
  → 批量 embedding → 写入 chunks → 更新 status=ready
  ```
  任一步失败则 `status=failed` 并写入 `error_message`。

### 7.4 混合检索（services/retrieval.py）

对同一个 `kb_id`：

1. **向量检索**：将问题 embedding 后，SQL 按余弦距离取 `VECTOR_TOP_K=20`：
   ```sql
   SELECT id, content, ... FROM chunks
   WHERE kb_id = :kb_id
   ORDER BY embedding <=> :query_vec
   LIMIT 20;
   ```
2. **BM25 检索**：
   - 用 `jieba.lcut_for_search` 对问题与所有候选块分词；
   - 用 `rank_bm25.BM25Okapi` 计算分数，取前 `BM25_TOP_K=20`；
   - 为控制内存，BM25 索引按 `kb_id` 缓存，且当该库切片数 > 5000 时，只对向量检索结果的前 500 条做 BM25（在 README 中说明该取舍）。
3. **RRF 融合**：
   ```
   score(chunk) = Σ 1 / (RRF_K + rank_i)
   ```
   两路结果按 RRF 分数降序，取前 20。

### 7.5 Rerank（services/rerank.py）

- `RERANK_ENABLED=false` 时直接返回融合后的前 `RERANK_TOP_N` 条。
- 开启时调用 `POST {RERANK_BASE_URL}/rerank`，请求体：
  ```json
  { "model": "BAAI/bge-reranker-v2-m3", "query": "...", "documents": ["..."], "top_n": 4 }
  ```
- 兼容返回结构：优先读 `results`（每项含 `index`、`relevance_score`），缺失时读 `data`。
- 调用失败时**降级**为不重排，并在响应头或日志中标记 `rerank_fallback`，不得让整个问答失败。

### 7.6 生成与引用（services/generator.py + prompts.py）

系统提示词（写死在 `prompts.py`，中文）：

```
你是知识库问答助手。只能依据【参考资料】回答问题。

规则：
1. 每个关键结论后必须标注引用编号，格式如 [1][2]。
2. 如果参考资料中没有相关内容，直接回答“根据现有资料无法回答该问题”，禁止编造。
3. 先给结论，再给要点，使用简体中文。
4. 不要提及“参考资料”“上下文”等系统词汇，直接作答。

【参考资料】
[1]（来源：员工手册.pdf 第5页）
……内容……

[2]（来源：财务制度.docx 第1页）
……内容……
```

- 参考资料按 rerank 后的顺序编号，最多 4 条；
- 每条内容截断到 1200 字符，总长度不超过 5000 字符；
- 调用 `POST {LLM_BASE_URL}/chat/completions`，`stream=true`；
- 解析 SSE：逐行读取 `data: {...}`，取 `choices[0].delta.content` 转发给前端；`data: [DONE]` 结束；
- 统计 usage：优先使用返回的 `usage`，缺失时用 `tiktoken` 近似（失败则按字符数 / 1.6 估算）。

**引用映射（services/generator.py 内）**：把最终回答中出现的 `[n]` 与编号映射回 chunk，构建 `citations` 数组。回答里没有出现的引用编号不返回。

### 7.7 多轮记忆

- 取当前会话最近 6 条消息（3 轮）+ 当前问题构成上下文；
- 历史消息总字符超过 2000 时，从最早的消息开始丢弃，直到不超限；
- 只把历史的 `user` 与 `assistant` 内容传入，不带历史的 citations；
- 检索查询用**当前问题原文**（不做指代消解，README 中注明这是已知局限）。

### 7.8 拒答策略

- 检索结果为空，或 rerank 最高分低于阈值（`RERANK_MIN_SCORE=0.1`，可配置）时，不走模型，直接返回固定文案：
  “根据现有资料无法回答该问题。”
- 该回答同样写入消息表，`citations` 为空数组。

---

## 8. 评测系统（services/evaluator.py）

### 8.1 测试集格式（eval/dataset.sample.csv）

```csv
question,expected_answer,expected_doc,expected_page,expected_keywords
报销流程是什么？,员工先提交报销单再由主管审批,员工手册.pdf,5,报销单|主管审批
年假有多少天？,入职满一年享受5天年假,员工手册.pdf,8,5天|年假
```

`expected_keywords` 用 `|` 分隔，用于关键词召回计算。

### 8.2 评测配置

默认跑 6 组（3 种切分策略 × Rerank 开关）：

```json
[
  {"strategy":"fixed","rerank":false},
  {"strategy":"fixed","rerank":true},
  {"strategy":"paragraph","rerank":false},
  {"strategy":"paragraph","rerank":true},
  {"strategy":"recursive","rerank":false},
  {"strategy":"recursive","rerank":true}
]
```

> 切换切分策略时，需要对当前知识库的文档**重新切分并重建向量**（写入临时表或先删除旧 chunks 再重建）。评测结束后恢复用户原本选择的策略。

### 8.3 指标定义

| 指标 | 定义 |
|---|---|
| `retrieval_hit_rate` | top4 检索结果中命中 `expected_doc` 且页号相差 ≤1 的比例 |
| `keyword_recall` | `expected_keywords` 在 top4 内容中出现的比例（按关键词个数平均） |
| `citation_hit_rate` | 回答中标注的引用编号对应的 chunk，属于期望文档的比例 |
| `answer_accuracy` | 用 LLM-as-judge 打分（1-5），≥4 记为正确；judge 失败时退化为关键词包含率 ≥0.6 |
| `p50_latency_ms` / `p95_latency_ms` | 端到端耗时 |
| `avg_tokens` | 平均 prompt + completion token |

LLM-as-judge 提示词（写在 `prompts.py`）：

```
你是严格的评分员。根据【标准答案】判断【模型回答】是否正确。
只输出 JSON：{"score": 1-5, "reason": "一句话理由"}
标准答案：{expected}
模型回答：{predicted}
```

### 8.4 评测执行

- 串行执行，避免打爆模型接口；
- 每条结果写入 `eval_results`，全部完成后汇总写入 `eval_runs.metrics`；
- 支持中途失败跳过该条并记录 `metrics.error`；
- 导出 Markdown 报表：一张 6 行对比表 + 每组配置的 Bad Case 列表（问题、期望、实际、命中情况）。

---

## 9. 前端要求

### 9.1 路由

| 路径 | 页面 | 说明 |
|---|---|---|
| `/login` | 登录/注册 | 同一页切换两个 Tab |
| `/kb` | 知识库列表 | 卡片列表 + 新建弹窗 |
| `/kb/:id` | 知识库详情 | 文档上传、文档状态、切片预览 |
| `/chat/:kbId` | 问答页 | 左侧会话列表 + 右侧对话区 + 右侧引用面板 |
| `/eval/:kbId` | 评测页 | 导入测试集、启动评测、结果表格 |

未登录访问任意页跳转 `/login`。Token 存 `localStorage`，请求统一带 `Authorization: Bearer`。

### 9.2 交互细节

- **上传**：支持点击与拖拽，上传后显示进度与状态标签（解析中/入库中/已完成/失败），每 2 秒轮询直到 ready 或 failed。
- **问答**：
  - 发送后立即显示用户气泡与“思考中”占位；
  - 用 `fetch` + `ReadableStream` 解析 SSE（不要用 EventSource，因为需要 POST）；
  - 逐字追加助手回答；
  - 回答中的 `[n]` 渲染为可点击角标，点击后在右侧引用面板高亮对应片段；
  - 引用面板展示：文件名、页码、片段内容。
- **会话**：自动以首条问题前 20 字作为会话标题。
- **评测页**：选择配置 → 显示进度（当前第几条/总数）→ 完成后展示对比表，可按指标排序。

### 9.3 样式

- 简洁、留白充分，主色用中性灰 + 单一强调色；
- 不使用花哨动画；
- 移动端不要求适配，但窗口缩到 1024px 不得错位。

---

## 10. 里程碑与验收标准

### M0：项目骨架与数据库
- 创建上述目录结构、`docker-compose.yml`、`.env.example`、`db/init.sql`；
- `docker compose up -d db` 后能用 `psql` 看到全部表；
- 后端 `/health` 返回 `{"code":0,"data":{"status":"ok"}}`。
- **验收**：`curl http://localhost:8000/health` 成功。

### M1：鉴权与知识库 CRUD
- 实现注册、登录、JWT 校验依赖；
- 知识库增删查接口可用；
- 未带 Token 访问返回 401。
- **验收**：用 curl 完成注册 → 登录 → 建库 → 查库全流程。

### M2：文档上传、解析、切分、入库
- 支持 PDF/DOCX/MD/TXT 上传；
- 后台完成解析 → 切分 → embedding → 入库，状态流转正确；
- `GET /documents/{id}/chunks` 能看到页码与内容；
- `pytest` 中 `test_chunker.py` 覆盖三种策略的边界（空文本、超长段、纯标点、重叠正确性）。
- **验收**：上传一份 10 页以上 PDF，状态变为 ready，切片数 > 10，随机抽查 3 个切片与原文一致。

### M3：检索与流式问答
- 向量 + BM25 + RRF 融合可用；
- SSE 事件顺序与格式符合第 6.4 节；
- 回答中引用编号能正确映射到 citations；
- 检索为空时返回固定拒答文案。
- **验收**：对已入库文档提问 3 个问题，均能流式返回，且至少 2 个回答带正确引用。

### M4：前端全流程
- 登录、知识库、上传、问答、会话历史全部可用；
- SSE 流式渲染正常，引用角标可点击；
- 刷新页面后会话历史仍在。
- **验收**：浏览器完成“注册 → 建库 → 上传 → 提问 → 点引用”全流程，无控制台报错。

### M5：评测系统
- 支持 CSV 导入、6 组配置评测、结果表格与 Markdown 导出；
- 指标计算符合第 8.3 节；
- 评测任务不阻塞其他接口（后台线程执行，前端轮询状态）。
- **验收**：用 10 条样例数据跑完 6 组配置，生成报表，表格中 6 行数据齐全。

### M6：部署与文档
- `docker compose up -d` 一键启动 db + backend + frontend；
- Nginx 反代 `/api` 到后端，前端静态资源正常；
- README 包含：项目简介、架构图（文字版即可）、启动步骤、环境变量说明、接口列表、评测结论截图占位、已知局限；
- `docs/bad-cases.md` 记录至少 5 个真实 Bad Case（问题、现象、原因、改法）。
- **验收**：在干净机器上按 README 从零启动成功。

---

## 11. 测试要求

只测纯函数，不测网络调用（网络部分用 mock）：

1. `test_chunker.py`：三种策略的输出块数、重叠、边界字符、页码继承。
2. `test_rrf.py`：两路结果融合排序正确、单路缺失时不报错。
3. `test_citation.py`：回答含 `[1][3]` 时只返回对应两条，越界编号被忽略。

全部通过：`cd backend && pytest -q`。

---

## 12. 交付物清单

- [ ] 可运行的 Docker Compose 项目
- [ ] `.env.example`（不含真实密钥）
- [ ] README.md（含启动步骤与验证命令）
- [ ] eval/dataset.sample.csv（10 条）
- [ ] eval/report_template.md（报表模板）
- [ ] docs/bad-cases.md（Bad Case 记录模板）
- [ ] pytest 全部通过

---

## 13. 明确不做（Out of Scope）

- 不做多租户、组织架构、复杂 RBAC（只有用户隔离）
- 不做 OCR、扫描件识别
- 不做文档在线编辑
- 不做移动端适配
- 不做模型微调
- 不做前端组件库封装
- 不做 WebSocket（问答只用 SSE）

---

## 14. README 中必须写明的已知局限

1. 多轮追问不做指代消解，检索只用当前问题；
2. BM25 在切片数超过 5000 时退化为局部计算；
3. 评测切换切分策略会重建向量，耗时较长；
4. Embedding 维度固定 1024，换模型需改表结构；
5. 上传解析为单进程后台线程，重启会丢失进行中的任务。
