"""应用配置：全部从环境变量读取，禁止硬编码任何密钥。

为了让本地开发无需额外依赖，这里实现了一个极简的 .env 加载器
（只支持 KEY=VALUE 与 # 注释），不引入 python-dotenv。
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """读取 .env（若存在）；已存在的环境变量优先，不会被覆盖。"""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _resolve_dir(raw: str) -> Path:
    """相对路径按项目根目录解析，方便本地开发。"""
    path = Path(raw)
    return path if path.is_absolute() else (BASE_DIR / path)


class Settings:
    """全局配置对象。"""

    def __init__(self) -> None:
        # 数据库
        self.database_url: str = _env(
            "DATABASE_URL", "postgresql+psycopg://rag:rag123@localhost:5432/rag"
        )

        # 鉴权
        self.jwt_secret: str = _env("JWT_SECRET", "please-change-this-secret")
        self.jwt_expire_minutes: int = _env_int("JWT_EXPIRE_MINUTES", 10080)
        self.jwt_algorithm: str = "HS256"

        # 上传
        self.upload_dir: Path = _resolve_dir(_env("UPLOAD_DIR", "data/uploads"))
        self.max_upload_mb: int = _env_int("MAX_UPLOAD_MB", 50)

        # 对话模型（OpenAI 兼容）
        self.llm_base_url: str = _env("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
        self.llm_api_key: str = _env("LLM_API_KEY")
        self.llm_model: str = _env("LLM_MODEL", "deepseek-chat")
        self.llm_temperature: float = _env_float("LLM_TEMPERATURE", 0.2)
        self.llm_max_tokens: int = _env_int("LLM_MAX_TOKENS", 1024)
        self.llm_timeout: int = _env_int("LLM_TIMEOUT", 60)

        # Embedding（OpenAI 兼容）
        self.embedding_base_url: str = _env(
            "EMBEDDING_BASE_URL", "https://api.siliconflow.cn/v1"
        ).rstrip("/")
        self.embedding_api_key: str = _env("EMBEDDING_API_KEY")
        self.embedding_model: str = _env("EMBEDDING_MODEL", "BAAI/bge-m3")
        self.embedding_dim: int = _env_int("EMBEDDING_DIM", 1024)
        self.embedding_batch: int = _env_int("EMBEDDING_BATCH", 16)

        # Rerank
        self.rerank_enabled: bool = _env_bool("RERANK_ENABLED", True)
        self.rerank_base_url: str = _env("RERANK_BASE_URL", "https://api.siliconflow.cn/v1").rstrip(
            "/"
        )
        self.rerank_api_key: str = _env("RERANK_API_KEY")
        self.rerank_model: str = _env("RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
        self.rerank_min_score: float = _env_float("RERANK_MIN_SCORE", 0.1)

        # 检索参数
        self.vector_top_k: int = _env_int("VECTOR_TOP_K", 20)
        self.bm25_top_k: int = _env_int("BM25_TOP_K", 20)
        self.rrf_k: int = _env_int("RRF_K", 60)
        self.rerank_top_n: int = _env_int("RERANK_TOP_N", 4)
        # BM25 全量索引的内存上限，超过后只对向量检索结果做局部 BM25
        self.bm25_max_chunks: int = _env_int("BM25_MAX_CHUNKS", 5000)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def model_configured(self) -> bool:
        return bool(self.llm_api_key and self.embedding_api_key)


settings = Settings()
