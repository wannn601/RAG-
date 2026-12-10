"""接口出入参的 Pydantic 模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ChunkStrategy = Literal["fixed", "paragraph", "recursive"]


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=72)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=72)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class KbCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    chunk_strategy: ChunkStrategy = "recursive"


class KbOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None = None
    chunk_strategy: str
    created_at: datetime
    document_count: int = 0
    chunk_count: int = 0


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kb_id: int
    filename: str
    file_type: str
    file_size: int
    page_count: int | None = None
    status: str
    error_message: str | None = None
    created_at: datetime


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chunk_index: int
    page_no: int | None = None
    content: str
    char_count: int


class ChatRequest(BaseModel):
    kb_id: int
    session_id: int | None = None
    question: str = Field(min_length=1)
    rerank: bool | None = None


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kb_id: int
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    citations: list[dict[str, Any]] = []
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    created_at: datetime


class EvalCaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question: str
    expected_answer: str
    expected_doc: str | None = None
    expected_page: int | None = None
    expected_keywords: str | None = None


class EvalCaseImportResult(BaseModel):
    imported: int
    skipped: int
    total: int


class EvalConfig(BaseModel):
    strategy: ChunkStrategy
    rerank: bool


class EvalRunRequest(BaseModel):
    kb_id: int
    configs: list[EvalConfig] | None = None


class EvalRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kb_id: int
    status: str
    config: Any
    metrics: dict[str, Any] = {}
    created_at: datetime


class EvalResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    case_id: int
    question: str
    expected_answer: str
    expected_doc: str | None = None
    expected_page: int | None = None
    predicted_answer: str | None = None
    retrieved_chunk_ids: list[int] = []
    metrics: dict[str, Any] = {}
    latency_ms: int = 0


class EvalRunDetail(EvalRunOut):
    results: list[EvalResultOut] = []
