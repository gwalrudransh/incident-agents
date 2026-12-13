import pytest

from incident_system.models import Reference
from incident_system.rag.retriever import KnowledgeIndex, Retriever
from tests.rag_fakes import BagOfWordsEmbedder, BrokenEmbedder


def ref(i: str, score: float = 0.5) -> Reference:
    return Reference(id=i, kind="runbook", title=f"t {i}", score=score, snippet="s", ref=i)


class StubRepo:
    def __init__(self, keyword: list[str], vector: list[str]) -> None:
        self.keyword, self.vector = keyword, vector
        self.vector_calls = 0

    async def search_runbooks(self, query: str, limit: int = 3) -> list[Reference]:
        return [ref(i) for i in self.keyword][:limit]

    async def search_runbooks_by_vector(self, vec: list[float], limit: int = 3) -> list[Reference]:
        self.vector_calls += 1
        return [ref(i) for i in self.vector][:limit]

    async def search_past_incidents(self, query: str, service: str | None = None,
                                    limit: int = 3) -> list[Reference]:
        return [ref(i) for i in self.keyword][:limit]

    async def search_past_incidents_by_vector(self, vec: list[float], service: str | None = None,
                                              limit: int = 3) -> list[Reference]:
        return [ref(i) for i in self.vector][:limit]


async def test_hybrid_puts_what_both_searches_found_first() -> None:
    repo = StubRepo(keyword=["a", "b", "c"], vector=["c", "d", "a"])
    out = await Retriever(repo, BagOfWordsEmbedder(), "hybrid").search_runbooks("q", 4)
    assert [r.id for r in out] == ["a", "c", "b", "d"]
    assert all(0 < r.score <= 1 for r in out)
    assert out[0].score > out[-1].score


async def test_keyword_mode_never_embeds() -> None:
    repo, emb = StubRepo(["a"], ["z"]), BagOfWordsEmbedder()
    out = await Retriever(repo, emb, "keyword").search_runbooks("q", 3)
    assert [r.id for r in out] == ["a"] and emb.calls == 0 and repo.vector_calls == 0


async def test_vector_mode_uses_only_vector_results() -> None:
    out = await Retriever(StubRepo(["a"], ["z", "y"]), BagOfWordsEmbedder(),
                          "vector").search_runbooks("q", 3)
    assert [r.id for r in out] == ["z", "y"]


@pytest.mark.parametrize("mode", ["hybrid", "vector"])
async def test_embedding_failure_falls_back_to_keyword_search(mode: str) -> None:
    retriever = Retriever(StubRepo(["a", "b"], ["z"]), BrokenEmbedder(), mode)  # type: ignore[arg-type]
    assert [r.id for r in await retriever.search_runbooks("q", 3)] == ["a", "b"]
    assert [r.id for r in await retriever.search_past_incidents("q", "orders-svc", 3)] == ["a", "b"]


async def test_no_embedder_means_keyword_search() -> None:
    out = await Retriever(StubRepo(["a"], ["z"]), None, "hybrid").search_runbooks("q", 3)
    assert [r.id for r in out] == ["a"]


class IndexRepo:
    def __init__(self) -> None:
        self.chunks = [("c1", "text one"), ("c2", "text two")]
        self.incidents = [("inc-1", "orders-svc bad_deploy")]
        self.saved: dict[str, list[float]] = {}

    async def chunks_missing_embedding(self) -> list[tuple[str, str]]:
        return self.chunks

    async def set_chunk_embeddings(self, v: dict[str, list[float]]) -> None:
        self.saved.update(v)

    async def incidents_missing_embedding(self) -> list[tuple[str, str]]:
        return self.incidents

    async def set_incident_embeddings(self, v: dict[str, list[float]]) -> None:
        self.saved.update(v)


async def test_index_sync_embeds_what_is_missing() -> None:
    repo = IndexRepo()
    n = await KnowledgeIndex(repo, BagOfWordsEmbedder()).sync()  # type: ignore[arg-type]
    assert n == 3 and set(repo.saved) == {"c1", "c2", "inc-1"}


async def test_index_sync_survives_a_broken_model() -> None:
    n = await KnowledgeIndex(IndexRepo(), BrokenEmbedder()).sync()  # type: ignore[arg-type]
    assert n == 0


class ReverseReranker:
    """Scores the last candidate highest, so reordering is visible."""

    async def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(i) for i in range(len(texts))]


class BrokenReranker:
    async def score(self, query: str, texts: list[str]) -> list[float]:
        raise RuntimeError("reranker not available")


async def test_reranker_reorders_the_fused_candidates() -> None:
    repo = StubRepo(keyword=["a", "b", "c"], vector=["c", "d", "a"])
    r = Retriever(repo, BagOfWordsEmbedder(), "hybrid", reranker=ReverseReranker())
    out = await r.search_runbooks("q", 3)
    assert [x.id for x in out] == ["d", "b", "c"]  # reverse of the fused order a, c, b, d
    assert out[0].score >= out[1].score >= out[2].score
    assert all(0 <= x.score <= 1 for x in out)


async def test_reranker_failure_keeps_the_fused_order() -> None:
    repo = StubRepo(keyword=["a", "b", "c"], vector=["c", "d", "a"])
    r = Retriever(repo, BagOfWordsEmbedder(), "hybrid", reranker=BrokenReranker())
    assert [x.id for x in await r.search_runbooks("q", 3)] == ["a", "c", "b"]


async def test_reranker_not_used_in_keyword_mode() -> None:
    r = Retriever(StubRepo(["a", "b"], ["z"]), BagOfWordsEmbedder(), "keyword",
                  reranker=ReverseReranker())
    assert [x.id for x in await r.search_runbooks("q", 3)] == ["a", "b"]
