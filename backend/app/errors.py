"""统一响应结构与业务异常。"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """业务异常：由 main.py 的异常处理器统一转换为 {"code","message","data"}。"""

    def __init__(self, message: str, code: int = 400, status_code: int = 400) -> None:
        super().__init__(message)
        self.message: str = message
        self.code: int = code
        self.status_code: int = status_code


def ok(data: Any = None, message: str = "ok") -> dict[str, Any]:
    """成功响应体。"""
    return {"code": 0, "message": message, "data": data}
