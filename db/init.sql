-- RAG 智能知识库问答系统：数据库初始化脚本
-- PostgreSQL 容器首次启动时自动执行；向量维度固定 1024（bge-m3）。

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
