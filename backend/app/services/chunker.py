"""文本切分：fixed / paragraph / recursive 三种策略。

设计要点：
- 逐页切分，保证 chunk 的 page_no 正确继承，切分不跨页；
- 每个策略有自己的默认块大小与重叠（fixed 500/50，paragraph 800，recursive 600/80），
  调用方显式传入 chunk_size / overlap 时以传入值为准；
- 过滤纯标点块，过短的块与相邻块合并，chunk_index 从 0 连续递增。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .parser import ParsedPage

# 三种策略的默认 (块大小, 重叠)
STRATEGY_PARAMS: dict[str, tuple[int, int]] = {
    "fixed": (500, 50),
    "paragraph": (800, 0),
    "recursive": (600, 80),
}

RECURSIVE_SEPARATORS: list[str] = ["\n\n", "\n", "。", "！", "？", "；"]

# 优先在这些字符之后断开，避免句子被截断
BREAK_CHARS = "。！？\n；"

MIN_CHUNK_CHARS = 50

_MEANINGFUL_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")


@dataclass
class ChunkDraft:
    chunk_index: int
    page_no: int | None
    content: str
    meta: dict = field(default_factory=dict)


def _is_meaningless(text: str) -> bool:
    """去掉标点与空白后没有任何有效字符，视为无意义块。"""
    return not _MEANINGFUL_RE.search(text)


def _break_position(window: str) -> int:
    """在窗口内找到最靠后的分隔符位置（返回分隔符之后的下标）。"""
    best = -1
    for char in BREAK_CHARS:
        index = window.rfind(char)
        if index > best:
            best = index
    return best + 1 if best >= 0 else -1


def split_fixed(text: str, size: int, overlap: int) -> list[str]:
    """按固定字符数切分，尽量在句末/换行处断开，相邻块重叠 overlap 字符。"""
    text = text.strip()
    if not text:
        return []
    if size <= 0:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + size, length)
        if end < length:
            cut = _break_position(text[start:end])
            # 断点太靠前会切出过短的块，直接按 size 硬切
            if cut > size // 2:
                end = start + cut
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= length:
            break
        start = min(max(end - overlap, start + 1), length)
    return chunks


def _split_keep(text: str, separator: str) -> list[str]:
    """按分隔符切分，并把分隔符保留在片段末尾，便于拼回原文。"""
    if separator not in text:
        return [text]
    parts = text.split(separator)
    last = len(parts) - 1
    pieces: list[str] = []
    for index, part in enumerate(parts):
        piece = part + (separator if index < last else "")
        if piece.strip():
            pieces.append(piece)
    return pieces


def _recursive_atoms(text: str, separators: list[str], size: int) -> list[str]:
    """递归切分成不超过 size 的原子片段。"""
    if len(text) <= size:
        return [text]
    if not separators:
        return [text[i : i + size] for i in range(0, len(text), size)]

    separator, rest = separators[0], separators[1:]
    pieces = _split_keep(text, separator)
    if len(pieces) <= 1:
        return _recursive_atoms(text, rest, size)

    atoms: list[str] = []
    for piece in pieces:
        if len(piece) <= size:
            atoms.append(piece)
        else:
            atoms.extend(_recursive_atoms(piece, rest, size))
    return atoms


def _pack(atoms: list[str], size: int, overlap: int) -> list[str]:
    """把原子片段合并到不超过 size 的块，块之间保留 overlap 字符重叠。"""
    chunks: list[str] = []
    buffer = ""
    for atom in atoms:
        if not buffer:
            buffer = atom
            continue
        if len(buffer) + len(atom) <= size:
            buffer += atom
            continue
        chunks.append(buffer)
        tail = buffer[-overlap:] if overlap > 0 else ""
        if tail and len(tail) + len(atom) <= size:
            buffer = tail + atom
        else:
            buffer = atom
    if buffer:
        chunks.append(buffer)
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def split_recursive(text: str, size: int, overlap: int) -> list[str]:
    """按分隔符优先级递归切分，再合并到 size 字符。"""
    text = text.strip()
    if not text:
        return []
    atoms = _recursive_atoms(text, RECURSIVE_SEPARATORS, size)
    return _pack(atoms, size, overlap)


def split_paragraph(text: str, size: int, overlap: int) -> list[str]:
    """按空行分段，累计到不超过 size 字符；单段超长时回退到递归/固定切分。"""
    text = text.strip()
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if len(paragraph) > size:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.extend(split_recursive(paragraph, size, overlap))
            continue
        if not buffer:
            buffer = paragraph
        elif len(buffer) + 2 + len(paragraph) <= size:
            buffer = f"{buffer}\n\n{paragraph}"
        else:
            chunks.append(buffer)
            buffer = paragraph
    if buffer:
        chunks.append(buffer)
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def _merge_short_chunks(chunks: list[str], min_chars: int = MIN_CHUNK_CHARS) -> list[str]:
    """把过短的块与相邻块合并，避免出现信息量过低的切片。"""
    merged: list[str] = []
    for chunk in chunks:
        if not merged:
            merged.append(chunk)
        elif len(chunk) < min_chars or len(merged[-1]) < min_chars:
            merged[-1] = f"{merged[-1]}\n{chunk}"
        else:
            merged.append(chunk)
    return merged


def chunk_pages(
    pages: list[ParsedPage],
    strategy: str = "recursive",
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[ChunkDraft]:
    """把分页文本切分成切片草稿。"""
    if strategy not in STRATEGY_PARAMS:
        raise ValueError(f"未知的切分策略：{strategy}")

    default_size, default_overlap = STRATEGY_PARAMS[strategy]
    size = chunk_size if chunk_size else default_size
    shift = default_overlap if overlap is None else overlap

    drafts: list[ChunkDraft] = []
    for page in pages:
        text = (page.text or "").strip()
        if not text:
            continue
        if strategy == "fixed":
            pieces = split_fixed(text, size, shift)
        elif strategy == "paragraph":
            pieces = split_paragraph(text, size, shift)
        else:
            pieces = split_recursive(text, size, shift)

        pieces = [piece.strip() for piece in pieces if piece.strip() and not _is_meaningless(piece)]
        pieces = _merge_short_chunks(pieces)

        for piece in pieces:
            drafts.append(
                ChunkDraft(
                    chunk_index=len(drafts),
                    page_no=page.page_no,
                    content=piece,
                    meta={"strategy": strategy},
                )
            )
    return drafts
