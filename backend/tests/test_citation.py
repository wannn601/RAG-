"""引用映射测试：只返回回答中出现的编号，越界编号忽略。"""

from __future__ import annotations

from app.services.generator import Reference, map_citations
from app.services.retrieval import RetrievedChunk


def _references(count: int) -> list[Reference]:
    references: list[Reference] = []
    for index in range(1, count + 1):
        chunk = RetrievedChunk(
            chunk_id=index * 10,
            document_id=index,
            filename=f"文档{index}.pdf",
            page_no=index,
            content=f"第 {index} 条原文",
            score=1.0,
        )
        references.append(Reference(index=index, chunk=chunk, prompt_text=chunk.content))
    return references


def test_only_referenced_indices_are_returned() -> None:
    citations = map_citations("结论一[1]，结论二[3]。", _references(3))

    assert [item["index"] for item in citations] == [1, 3]
    assert citations[0]["chunk_id"] == 10
    assert citations[1]["filename"] == "文档3.pdf"
    assert citations[1]["page_no"] == 3


def test_out_of_range_indices_are_ignored() -> None:
    citations = map_citations("答案[2][9][0]", _references(2))
    assert [item["index"] for item in citations] == [2]


def test_duplicate_indices_are_deduplicated() -> None:
    citations = map_citations("[1] 与 [1] 是同一处引用", _references(2))
    assert len(citations) == 1
    assert citations[0]["index"] == 1


def test_answer_without_citation_returns_empty() -> None:
    assert map_citations("根据现有资料无法回答该问题。", _references(3)) == []


def test_empty_answer_returns_empty() -> None:
    assert map_citations("", _references(3)) == []
