"""切分策略测试：三种策略的边界、重叠、页码继承。"""

from __future__ import annotations

from app.services.chunker import (
    STRATEGY_PARAMS,
    chunk_pages,
    split_fixed,
    split_paragraph,
    split_recursive,
)
from app.services.parser import ParsedPage


def _page(text: str, page_no: int = 1) -> ParsedPage:
    return ParsedPage(page_no=page_no, text=text)


def _long_sentences(count: int) -> str:
    return "".join(f"第{i}句话描述了一段比较长的业务规则内容。" for i in range(count))


# ---------------------------------------------------------------- 基本边界


def test_empty_pages_produce_no_chunks() -> None:
    assert chunk_pages([], "recursive") == []
    assert chunk_pages([_page("   \n\n  ")], "fixed") == []
    assert chunk_pages([_page("")], "paragraph") == []


def test_pure_punctuation_is_filtered() -> None:
    drafts = chunk_pages([_page("。。。！！！？？？；；；")], "recursive")
    assert drafts == []


def test_chunk_index_is_continuous_and_page_inherited() -> None:
    pages = [_page(_long_sentences(80), page_no=1), _page(_long_sentences(80), page_no=2)]
    drafts = chunk_pages(pages, "recursive")

    assert len(drafts) > 2
    assert [draft.chunk_index for draft in drafts] == list(range(len(drafts)))
    assert drafts[0].page_no == 1
    assert drafts[-1].page_no == 2
    assert all(draft.page_no in (1, 2) for draft in drafts)
    # 页面切换后页码单调不降
    page_numbers = [draft.page_no for draft in drafts]
    assert page_numbers == sorted(page_numbers)
    assert all(draft.meta["strategy"] == "recursive" for draft in drafts)


def test_min_length_chunks_are_merged() -> None:
    drafts = chunk_pages([_page("第一段很短。\n\n第二段也很短。")], "paragraph")
    assert len(drafts) == 1
    assert "第一段很短" in drafts[0].content and "第二段也很短" in drafts[0].content


# ---------------------------------------------------------------- fixed


def test_fixed_split_respects_size_and_overlap() -> None:
    text = _long_sentences(200)
    chunks = split_fixed(text, 500, 50)

    assert len(chunks) > 1
    assert all(len(chunk) <= 500 for chunk in chunks)
    assert all(chunk.strip() for chunk in chunks)
    # 相邻块保留 50 字符重叠
    for previous, current in zip(chunks, chunks[1:]):
        assert current.startswith(previous[-50:])


def test_fixed_split_breaks_on_sentence_end() -> None:
    text = "甲" * 480 + "。" + "乙" * 400
    chunks = split_fixed(text, 500, 50)
    # 断在句号之后，而不是句中
    assert chunks[0].endswith("。")


def test_fixed_split_handles_no_separator_text() -> None:
    chunks = split_fixed("字" * 1200, 500, 50)
    assert [len(chunk) for chunk in chunks] == [500, 500, 300]


def test_each_strategy_keeps_chunks_under_limit() -> None:
    text = _long_sentences(300)
    for strategy, (size, _) in STRATEGY_PARAMS.items():
        drafts = chunk_pages([_page(text)], strategy)
        assert drafts, strategy
        # 允许「过短块与相邻块合并」带来的少量超出，但不应翻倍
        assert max(len(draft.content) for draft in drafts) <= size + 120, strategy


# ---------------------------------------------------------------- paragraph


def test_paragraph_groups_short_paragraphs() -> None:
    paragraphs = [f"段落{i}：这里是一段说明文字，长度超过十个字符。" for i in range(80)]
    text = "\n\n".join(paragraphs)
    chunks = split_paragraph(text, 800, 0)

    assert len(chunks) > 1
    assert all(len(chunk) <= 800 for chunk in chunks)
    assert all("\n\n" in chunk for chunk in chunks)


def test_paragraph_long_single_paragraph_falls_back() -> None:
    chunks = split_paragraph("字" * 2000, 800, 0)
    assert len(chunks) == 3
    assert all(len(chunk) <= 800 for chunk in chunks)


# ---------------------------------------------------------------- recursive


def test_recursive_prefers_paragraph_separator() -> None:
    text = ("甲" * 250 + "。") * 4
    chunks = split_recursive(text, 600, 80)
    assert len(chunks) >= 2
    assert sum(len(chunk) for chunk in chunks) > len(text)  # 存在重叠


def test_recursive_overlap_content_is_shared() -> None:
    text = "".join(f"这是第{i}个要点，需要被切开处理。" for i in range(80))
    chunks = split_recursive(text, 200, 40)
    assert len(chunks) > 1
    for previous, current in zip(chunks, chunks[1:]):
        tail = previous[-20:]
        assert tail in current


def test_recursive_on_oversized_single_sentence() -> None:
    chunks = split_recursive("字" * 1500, 600, 80)
    assert len(chunks) == 3
    assert all(len(chunk) <= 600 for chunk in chunks)
