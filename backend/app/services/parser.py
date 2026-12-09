"""文档解析：统一输出 ParsedDocument（分页文本）。

支持 PDF / DOCX / MD / TXT，全部在解析后做一次文本清洗。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import markdown as markdown_lib
from docx import Document as DocxDocument
from pypdf import PdfReader

from ..errors import AppError

# 扩展名 → 内部文件类型
SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "md",
    ".txt": "txt",
}


@dataclass
class ParsedPage:
    page_no: int
    text: str


@dataclass
class ParsedDocument:
    pages: list[ParsedPage] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)


def detect_file_type(filename: str) -> str | None:
    """根据扩展名判断文件类型，不支持时返回 None。"""
    return SUPPORTED_EXTENSIONS.get(Path(filename).suffix.lower())


def clean_text(text: str) -> str:
    """统一换行、合并多余空行与空格、去掉行首行尾空白。"""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 连续 2 个以上空格（含制表符、全角空格）合并为 1 个
    text = re.sub(r"[ \t\u3000]{2,}", " ", text)
    lines = [line.strip() for line in text.split("\n")]
    text = "\n".join(lines)
    # 连续 3 个以上空行合并为 1 个空行
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _read_text_file(path: Path) -> str:
    """按常见中文编码依次尝试读取纯文本文件。"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


def _markdown_to_text(raw: str) -> str:
    """把 Markdown 转成纯文本，保留段落结构（\n\n）。"""
    try:
        html = markdown_lib.markdown(raw)
    except Exception:  # 解析失败时退回原文，不影响入库
        return raw
    html = html.replace("</p>", "\n\n").replace("<br />", "\n").replace("</li>", "\n")
    text = re.sub(r"<[^>]+>", "", html)
    return text


def _parse_pdf(path: Path) -> list[ParsedPage]:
    reader = PdfReader(str(path))
    pages: list[ParsedPage] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            raw = page.extract_text() or ""
        except Exception:
            raw = ""
        text = clean_text(raw)
        if text:
            pages.append(ParsedPage(page_no=index, text=text))
    return pages


def _parse_docx(path: Path) -> list[ParsedPage]:
    document = DocxDocument(str(path))
    paragraphs = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    text = clean_text("\n".join(paragraphs))
    return [ParsedPage(page_no=1, text=text)] if text else []


def _parse_plain(path: Path, is_markdown: bool) -> list[ParsedPage]:
    raw = _read_text_file(path)
    if is_markdown:
        raw = _markdown_to_text(raw)
    text = clean_text(raw)
    return [ParsedPage(page_no=1, text=text)] if text else []


def parse_file(path: Path, file_type: str) -> ParsedDocument:
    """解析文件，返回分页文本。解析失败抛 AppError（中文提示）。"""
    if not path.is_file():
        raise AppError("文件不存在或已被删除", code=404, status_code=404)
    try:
        if file_type == "pdf":
            pages = _parse_pdf(path)
        elif file_type == "docx":
            pages = _parse_docx(path)
        elif file_type == "md":
            pages = _parse_plain(path, is_markdown=True)
        elif file_type == "txt":
            pages = _parse_plain(path, is_markdown=False)
        else:
            raise AppError(f"不支持的文件类型：{file_type}", code=400, status_code=400)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(f"文档解析失败：{exc}", code=500, status_code=500) from exc
    if not pages:
        raise AppError("文档内容为空，未提取到可用文本", code=400, status_code=400)
    return ParsedDocument(pages=pages)
