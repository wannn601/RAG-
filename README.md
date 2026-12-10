# RAG 智能知识库问答系统

> **版本**：v1.0.0　|　**仓库**：<https://github.com/wannn601/RAG->　|　**展示页**：<https://wannn601.github.io/RAG-/>　|　**技术栈**：FastAPI · PostgreSQL/pgvector · React/Vite

一个手写核心链路的 **检索增强生成（RAG）** 知识库问答系统：上传文档 → 自动解析 / 切分 / 向量化入库 → 混合检索（向量 + BM25 + RRF）→ Rerank → 大模型流式作答并给出可点击的引用出处，同时提供 6 组检索配置的离线评测与 Markdown 报表。

不使用 LangChain / LlamaIndex 等封装框架，解析、切分、检索、融合、引用映射、评测指标全部手写，便于讲解与二次开发。

## 功能一览

| 模块 | 能力 |
| --- | --- |
| 鉴权 | 邮箱注册 / 登录，JWT Bearer 鉴权，用户级数据隔离 |
| 知识库 | 创建 / 列表 / 详情（文档数、切片数）/ 删除（级联清理文档、切片、文件） |
| 文档 | PDF / DOCX / MD / TXT 上传（≤50MB），后台线程解析 → 切分 → Embedding → 入库，状态 `pending → parsing → indexing → ready/failed`，前端每 2 秒轮询 |
| 检索 | 向量检索（pgvector 余弦距离）+ jieba/rank-bm25 关键词检索 + RRF 融合，Rerank 失败自动降级 |
| 问答 | `POST /chat/stream` SSE 流式输出：`citations → delta* → done`，回答中 `[n]` 角标可点击定位原文 |
| 会话 | 自动以首条问题前 20 字命名，历史消息持久化，多轮记忆（最近 3 轮 / 2000 字符） |
| 拒答 | 检索为空或 Rerank 最高分 < `RERANK_MIN_SCORE` 时直接返回固定文案，不调用模型 |
| 评测 | CSV 测试集导入、6 组配置（3 切分策略 × Rerank 开关）串行评测、逐条明细、汇总指标、Markdown 导出 |

## 技术栈

- 后端：Python 3.11 + FastAPI + Uvicorn，同步 SQLAlchemy 2.0 + psycopg
- 存储：PostgreSQL 16 + pgvector（`vector(1024)`，HNSW 索引）
- 解析：pypdf、python-docx、Markdown
- 中文检索：jieba + rank-bm25（RRF 融合）
- 模型：httpx 直连 OpenAI 兼容接口（DeepSeek 对话 / 硅基流动 Embedding + Rerank）
- 前端：React 18 + Vite 5 + TypeScript + React Router + TailwindCSS + react-markdown
- 部署：Docker Compose + Nginx（`/api` 反代 + SSE 关闭缓冲）
- 测试：pytest（只测纯函数）

## 架构（文字版）

```
浏览器（React + Vite）
   │  /api/v1  （主流程同步接口 + 问答 SSE）
   ▼
Nginx（前端静态资源 + /api 反代）
   ▼
FastAPI
 ├─ api/auth, kb, documents, sessions, chat, eval   路由、鉴权、所有权校验
 ├─ services/parser      PDF/DOCX/MD/TXT → 分页文本（清洗）
 ├─ services/chunker     fixed / paragraph / recursive 三种切分
 ├─ services/embedding   批量 Embedding（重试 2 次）+ 写入 chunks（pgvector）
 ├─ services/retrieval   pgvector 余弦检索 + BM25 缓存 + RRF 融合
 ├─ services/rerank      bge-reranker，失败降级并记录 rerank_fallback
 ├─ services/generator   参考资料编排、流式生成、[n] → citations 映射
 └─ services/evaluator   切换策略重建切片、逐条评测、指标汇总、judge 降级
   │
   ▼
PostgreSQL 16 + pgvector
（users / knowledge_bases / documents / chunks / chat_sessions / messages / eval_cases / eval_runs / eval_results）
```

请求链路：

```
上传：HTTP 上传 → 落盘 → 建 documents(pending) → 后台线程(parsing→indexing→ready)
问答：问题 → Embedding → 向量 Top20 + BM25 Top20 → RRF → Rerank Top4
      → 拒答判断 → DeepSeek 流式生成 → 引用映射 → 落库
评测：CSV → 逐组配置（必要时重建切片）→ 检索/生成/judge → 指标汇总 → 导出 Markdown
```

## 目录结构

```
.
├─ docker-compose.yml        # db + backend + frontend 一键启动
├─ .env.example              # 环境变量模板（不含真实密钥）
├─ db/init.sql               # 建表 + pgvector 扩展 + HNSW 索引
├─ backend/
│  ├─ Dockerfile
│  ├─ requirements.txt
│  ├─ pytest.ini
│  ├─ app/{main,config,db,models,schemas,deps,prompts,errors}.py
│  ├─ app/api/{auth,kb,documents,chat,sessions,eval}.py
│  ├─ app/services/{parser,chunker,embedding,retrieval,rerank,generator,evaluator}.py
│  └─ tests/{test_chunker,test_rrf,test_citation}.py
├─ frontend/
│  ├─ Dockerfile / nginx.conf / vite.config.ts / tailwind.config.js
│  └─ src/{main,App,api,types}.tsx? + components/ + pages/
├─ eval/{dataset.sample.csv,report_template.md}
└─ docs/bad-cases.md
```

## 快速启动

### 1. Docker Compose（推荐）

```bash
cp .env.example .env          # Windows: copy .env.example .env
# 按需填写 LLM_API_KEY / EMBEDDING_API_KEY / RERANK_API_KEY
docker compose up -d --build
```

- 前端：<http://localhost:3000>
- 后端：<http://localhost:8000/health> → `{"code":0,"message":"ok","data":{"status":"ok"}}`
- 接口文档：<http://localhost:8000/docs>
- 首次启动时 PostgreSQL 会自动执行 `db/init.sql` 建表（数据卷已存在时不会重复执行；如需重建：`docker compose down -v`）

### 2. 本地开发

```bash
# 数据库（只起 db，也可以用本机 PostgreSQL 16 + pgvector）
docker compose up -d db

# 后端
cd backend
python -m venv .venv && .venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
# 本地跑后端时把 DATABASE_URL 的主机改成 localhost，并指定 UPLOAD_DIR
set DATABASE_URL=postgresql+psycopg://rag:rag123@localhost:5432/rag
set UPLOAD_DIR=./data/uploads
uvicorn app.main:app --reload --port 8000

# 前端
cd frontend
npm install
npm run dev          # http://localhost:5173，/api 代理到 http://127.0.0.1:8000
```

> 没有配置模型密钥时系统仍可启动：上传会在后台失败并提示“未配置模型服务密钥”，问答会通过 SSE `event: error` 返回同样的中文提示。

### 3. 测试

```bash
cd backend && pytest -q
```

### 4. 常见问题：端口被占用

- 后端默认 `8000`，前端开发服务器 `5173`，Docker 前端 `3000`。
- 本地改后端端口：`uvicorn app.main:app --port 8010`，同时把 `frontend/vite.config.ts` 里的 `proxy.target` 改成 `http://127.0.0.1:8010`。
- Docker 改宿主机端口：只改 `docker-compose.yml` 中 `backend.ports`（如 `"8010:8000"`）。容器内 Nginx 仍然反代 `backend:8000`，不需要改 `nginx.conf`。
- 前端端口：`npm run dev -- --port 5174`。

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://rag:rag123@localhost:5432/rag` | 同步 SQLAlchemy 连接串（docker 内主机名为 `db`） |
| `JWT_SECRET` | `please-change-this-secret` | JWT 签名密钥，生产必改 |
| `JWT_EXPIRE_MINUTES` | `10080` | Token 有效期（分钟） |
| `UPLOAD_DIR` | `data/uploads`（docker 为 `/data/uploads`） | 上传文件目录 |
| `MAX_UPLOAD_MB` | `50` | 单文件大小上限 |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | DeepSeek / 空 / `deepseek-chat` | 对话模型（OpenAI 兼容） |
| `LLM_TEMPERATURE` / `LLM_MAX_TOKENS` / `LLM_TIMEOUT` | `0.2` / `1024` / `60` | 生成参数 |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` | 硅基流动 / 空 / `BAAI/bge-m3` | Embedding |
| `EMBEDDING_DIM` / `EMBEDDING_BATCH` | `1024` / `16` | 向量维度（与表结构绑定）与批量大小 |
| `RERANK_ENABLED` / `RERANK_BASE_URL` / `RERANK_API_KEY` / `RERANK_MODEL` | `true` / 硅基流动 / 空 / `BAAI/bge-reranker-v2-m3` | 重排服务 |
| `RERANK_MIN_SCORE` | `0.1` | 拒答阈值（仅重排生效时判断） |
| `VECTOR_TOP_K` / `BM25_TOP_K` / `RRF_K` / `RERANK_TOP_N` | `20` / `20` / `60` / `4` | 检索参数 |

## 接口列表

统一前缀 `/api/v1`，统一返回 `{ "code": 0, "message": "ok", "data": ... }`；出错时 `code` 非 0、`message` 为中文提示，HTTP 状态码同步正确。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查（无前缀，供容器探活） |
| POST | `/auth/register` | 注册 `{email, password}` |
| POST | `/auth/login` | 登录，返回 `{access_token, token_type}` |
| GET | `/auth/me` | 当前用户 |
| POST | `/kb` | 创建知识库 `{name, description?, chunk_strategy?}` |
| GET | `/kb` | 知识库列表（含文档数、切片数） |
| GET | `/kb/{id}` | 知识库详情 |
| DELETE | `/kb/{id}` | 删除知识库（级联文档、切片与磁盘文件） |
| POST | `/kb/{id}/documents` | 上传文档（multipart，字段 `file`） |
| GET | `/kb/{id}/documents` | 文档列表（含状态） |
| GET | `/documents/{id}` | 单个文档状态（前端轮询） |
| DELETE | `/documents/{id}` | 删除文档及其切片 |
| GET | `/documents/{id}/chunks` | 切片列表（页码、内容、字符数） |
| GET | `/retrieval/search?kb_id=&query=&top_k=4&rerank=` | 检索调试：与问答同链路（向量+BM25+RRF+Rerank），不经过生成 |
| POST | `/chat/stream` | SSE 问答 `{kb_id, session_id?, question}` |
| GET | `/sessions?kb_id=` | 会话列表 |
| GET | `/sessions/{id}/messages` | 会话历史 |
| DELETE | `/sessions/{id}` | 删除会话 |
| POST | `/eval/cases/import` | 导入 CSV（multipart：`kb_id` + `file`） |
| GET | `/eval/cases?kb_id=` | 测试用例列表 |
| POST | `/eval/run` | 启动评测 `{kb_id, configs?}`，默认 6 组 |
| GET | `/eval/runs?kb_id=` | 评测记录 |
| GET | `/eval/runs/{id}` | 单次评测（逐条明细 + 汇总指标 + 进度） |
| GET | `/eval/runs/{id}/export` | 导出 Markdown 报表 |

SSE 事件顺序固定：

```
event: citations   data: {"citations":[{"index":1,"chunk_id":42,...}]}
event: delta       data: {"text":"根据"}
event: done        data: {"message_id":12,"usage":{...},"latency_ms":1832,"retrieved":[...]}
event: error       data: {"message":"未配置模型服务密钥（LLM_API_KEY），无法生成回答"}
```

请求体可选字段 `rerank`（true/false）按请求切换是否重排，不传时用 `RERANK_ENABLED`；`done` 事件里的 `retrieved` 是最终排序的前 4 条检索结果（含 `filename`、`page_no`、`score`），口径与 `/retrieval/search` 完全一致。

> 新会话创建时服务端通过响应头 `X-Session-Id` 返回会话 ID，前端据此续聊。
> 单次问题长度上限 2000 字，超长返回 400 与中文提示（避免超出模型上下文）。

## 验收自查记录

| 里程碑 | 验证方式 | 结果 |
| --- | --- | --- |
| M0 骨架与数据库 | `db/init.sql` 建表后查询 9 张表；`GET /health` | 9 张表齐全；`/health` 返回 `{"code":0,"data":{"status":"ok"}}` |
| M1 鉴权与知识库 | 注册 → 登录 → `/auth/me` → 建库 → 查库；无 Token 访问 | 全部 200；无 Token 返回 401 |
| M2 上传解析入库 | 上传 12 页 PDF / DOCX / MD / TXT，轮询状态 → ready；查看切片 | PDF `page_count=12`、切片 12 个，页码 1..12 与原文一致；`char_count` 与内容长度一致 |
| M3 检索与流式问答 | 对已入库文档提问，解析 SSE；空库提问 | 事件顺序 `citations → delta* → done`；回答 `[1][2]` 正确映射；空库返回固定拒答文案 |
| M4 前端全流程 | 浏览器注册 → 建库 → 拖拽上传 → 提问 → 点击引用角标 | 全流程通过，引用角标可点击并高亮右侧片段，刷新后会话与历史仍在，控制台无报错 |
| M5 评测系统 | 导入 5 条 CSV，跑默认 6 组配置，导出报表 | 6 组配置全部完成，表格 6 行，导出 Markdown 含对比表与 Bad Case 分区 |
| M6 部署与文档 | `docker compose up -d` | 编排与 Nginx 配置已就绪；本机无 Docker，容器启动需在装有 Docker 的机器上执行（见下方说明） |

> **验证环境说明**：交付前的自测在 Windows + Python 3.11 + PostgreSQL 16 上完成。由于本机没有 Docker 与 pgvector 扩展，数据库侧使用了一份仅存于本地临时目录的 pgvector 兼容垫片（`vector` 域 + plpgsql 余弦距离函数 + 同名 `<=>` 操作符）来跑通全部接口；SQL 语句与 ORM 映射完全一致，`db/init.sql` 与 `docker-compose.yml` 未做任何测试专用改动。Docker 一键启动需在装有 Docker Desktop / Docker Engine 的机器上验证。

## 评测方法

1. 在知识库详情页准备语料，导入 `eval/dataset.sample.csv` 格式的测试集（字段：`question, expected_answer, expected_doc, expected_page, expected_keywords`，关键词用 `|` 分隔）；
2. 评测页勾选配置（默认 6 组），点击“开始评测”，后台串行执行并回写进度；
3. 完成后查看对比表（可按任一指标排序），点击“导出 Markdown”得到报表。

指标口径：

- `retrieval_hit_rate`：top4 检索结果中命中 `expected_doc` 且页码相差 ≤1 的比例；
- `keyword_recall`：`expected_keywords` 在 top4 内容中出现的比例（按关键词平均）；
- `citation_hit_rate`：回答中引用编号对应切片属于期望文档的比例；
- `answer_accuracy`：LLM-as-judge 1–5 分，≥4 记为正确；judge 失败退化为关键词包含率 ≥0.6；
- `p50/p95_latency_ms`、`avg_tokens`：端到端耗时与 token 消耗。

### 离线评测脚本（6 组配置 × 自定义测试集）

`eval_package/RAG/run_eval.py` 用接口完成 3 种切分策略 × Rerank 开关的 6 组对比，
输出 6 个明细 CSV、`summary.csv` 与 `report.md`：

```bash
python eval_package/RAG/run_eval.py \
  --base-url http://localhost:8000/api/v1 \
  --email eval_rag@example.com --password eval123456 \
  --top-k 4 --out eval_package/RAG/results --limit 5   # --limit 0 全量
```

- 3 个知识库自动命名为 `eval_fixed` / `eval_paragraph` / `eval_recursive`，已存在则复用；
- 语料默认读取 `data/eval_corpus/*.pdf`，测试集默认 `eval_package/RAG/测试集-40题.csv`；
- judge 与生成使用同一套 `LLM_*` 配置，`temperature=0`；成本单价读 `LLM_INPUT_PRICE_PER_1K` / `LLM_OUTPUT_PRICE_PER_1K`（未配置记 0）。

> 评测结论截图占位（待补充）：配置好模型密钥跑完 6 组配置后，把评测页截图或导出的
> `eval-run-<id>.md` 报表放到 `docs/` 下，并在本节补充结论（哪种策略最好、Rerank 收益与延迟代价）。

## 已知局限

1. 多轮追问不做指代消解，检索只用当前问题原文；
2. BM25 在切片数超过 5000 时退化为局部计算（只对向量召回的前 500 条做 BM25）；
3. 评测切换切分策略会删除并重建该知识库的全部切片与向量，耗时较长；
4. Embedding 维度固定 1024，更换模型需要改表结构与 `EMBEDDING_DIM`；
5. 上传解析为单进程后台线程，服务重启会丢失进行中的任务（状态停留在 `parsing/indexing`）；
6. PDF 文本抽取依赖 pypdf，扫描件、复杂表格与部分内嵌字体的 PDF 可能出现乱序或缺字；
7. Rerank 调用失败会静默降级（日志标记 `rerank_fallback`），此时引用相关性可能下降。

## 安全与配置提醒

- 仓库内只有 `.env.example`，真实密钥请写入 `.env`（已 gitignore）或部署环境变量；
- `JWT_SECRET` 上线前务必更换；
- 上传文件只做扩展名与大小校验，未做病毒扫描，生产环境建议补充。
