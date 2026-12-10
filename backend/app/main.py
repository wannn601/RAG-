"""FastAPI 应用入口：路由挂载、统一响应与异常处理。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import auth, chat, documents, eval, kb, retrieval, sessions
from .config import settings
from .errors import AppError

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s"
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """启动时确保上传目录存在。"""
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    logger.info("上传目录：%s", settings.upload_dir)
    yield


app = FastAPI(title="RAG 智能知识库问答系统", version="1.0.0", lifespan=lifespan)

# 前端与后端同域部署（Nginx 反代），本地开发时允许跨域
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(kb.router, prefix=API_PREFIX)
app.include_router(documents.router, prefix=API_PREFIX)
app.include_router(retrieval.router, prefix=API_PREFIX)
app.include_router(chat.router, prefix=API_PREFIX)
app.include_router(sessions.router, prefix=API_PREFIX)
app.include_router(eval.router, prefix=API_PREFIX)


def _error(message: str, code: int, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "data": None},
    )


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    return _error(exc.message, exc.code, exc.status_code)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = exc.errors()
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        message = f"参数校验失败：{location} {first.get('msg', '')}".strip()
    else:
        message = "参数校验失败"
    return _error(message, 400, 400)


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) else "请求失败"
    return _error(detail, exc.status_code, exc.status_code)


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未捕获异常：%s", exc)
    return _error("服务器内部错误", 500, 500)


@app.get("/health", tags=["系统"])
def health() -> dict:
    return {"code": 0, "message": "ok", "data": {"status": "ok"}}
