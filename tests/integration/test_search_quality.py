"""Search quality with the real embedding model (downloads it once). `make test-model`."""

from pathlib import Path

import pytest
import yaml

from eval.retrieval_metrics import dedupe_in_order, retrieval_metrics
from incident_system.db.repo import IncidentRepo
from incident_system.rag.embedder import FastEmbedder
from incident_system.rag.retriever import KnowledgeIndex, Retriever

pytestmark = [pytest.mark.integration, pytest.mark.model]
QUERIES = yaml.safe_load((Path(__file__).parents[2] / "eval/retrieval/queries.yaml").read_text())


@pytest.fixture
async def embedder(repo: IncidentRepo) -> FastEmbedder:
    e = FastEmbedder()
    assert await KnowledgeIndex(repo, e).sync() > 0
    return e


async def _top(repo: IncidentRepo, e: FastEmbedder, mode: str, query: str) -> str:
    found = await Retriever(repo, e, mode).search_runbooks(query, 5)  # type: ignore[arg-type]
    return dedupe_in_order([r.ref for r in found])[0]


async def test_meaning_finds_what_keywords_miss(repo: IncidentRepo, embedder: FastEmbedder) -> None:
    q = "partition is at 100 percent and the database cannot write"  # shares no key words
    assert await _top(repo, embedder, "keyword", q) != "runbooks/disk-full.md"
    assert await _top(repo, embedder, "vector", q) == "runbooks/disk-full.md"
    assert await _top(repo, embedder, "hybrid", q) == "runbooks/disk-full.md"


async def test_hybrid_is_at_least_as_good_as_keywords(repo: IncidentRepo,
                                                      embedder: FastEmbedder) -> None:
    expected = [str(q["expected"]) for q in QUERIES]
    scores: dict[str, dict[str, float]] = {}
    for mode in ("keyword", "hybrid"):
        r = Retriever(repo, embedder, mode)  # type: ignore[arg-type]
        ranked = [dedupe_in_order([x.ref for x in await r.search_runbooks(str(q["query"]), 10)])
                  for q in QUERIES]
        scores[mode] = retrieval_metrics(ranked, expected)
    assert scores["hybrid"]["hit@1"] >= scores["keyword"]["hit@1"]
    assert scores["hybrid"]["mrr"] >= scores["keyword"]["mrr"]
    assert scores["hybrid"]["hit@3"] >= 0.85
