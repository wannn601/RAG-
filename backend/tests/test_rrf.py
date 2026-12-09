"""RRF 融合测试：排序正确、单路缺失不报错。"""

from __future__ import annotations

from app.services.retrieval import RetrievedChunk, rrf_fuse


def _chunk(chunk_id: int, score: float = 0.0) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=1,
        filename="员工手册.pdf",
        page_no=1,
        content=f"切片 {chunk_id}",
        score=score,
    )


def test_rrf_ranks_by_reciprocal_rank_sum() -> None:
    vector_results = [_chunk(1), _chunk(2), _chunk(3)]
    bm25_results = [_chunk(3), _chunk(4)]

    fused = rrf_fuse([vector_results, bm25_results], k=60, top_n=10)

    # 3 同时出现在两路，RRF 分数最高
    assert fused[0].chunk_id == 3
    assert len(fused) == 4
    assert [item.chunk_id for item in fused] == [3, 1, 2, 4]
    # 分数单调不增
    scores = [item.score for item in fused]
    assert scores == sorted(scores, reverse=True)


def test_rrf_score_matches_formula() -> None:
    fused = rrf_fuse([[_chunk(1)], [_chunk(1)]], k=60, top_n=5)
    assert fused[0].score == 1 / 61 + 1 / 61


def test_rrf_handles_missing_list() -> None:
    only_vector = rrf_fuse([[_chunk(1), _chunk(2)], []], k=60, top_n=5)
    assert [item.chunk_id for item in only_vector] == [1, 2]

    only_bm25 = rrf_fuse([[], [_chunk(5)]], k=60, top_n=5)
    assert [item.chunk_id for item in only_bm25] == [5]

    assert rrf_fuse([[], []]) == []


def test_rrf_truncates_to_top_n() -> None:
    fused = rrf_fuse([[_chunk(i) for i in range(1, 11)]], k=60, top_n=3)
    assert len(fused) == 3
    assert [item.chunk_id for item in fused] == [1, 2, 3]
