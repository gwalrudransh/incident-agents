import pytest

from incident_system.db.repo import IncidentRepo
from incident_system.models import IncidentStatus
from tests.integration.test_repo import _incident  # pyright: ignore[reportPrivateUsage]
from tests.rag_fakes import BagOfWordsEmbedder

pytestmark = pytest.mark.integration


async def test_runbooks_are_stored_as_sections(repo: IncidentRepo) -> None:
    refs = await repo.search_runbooks("connection pool timeout", limit=3)
    assert refs[0].ref.startswith("runbooks/db-pool-exhaustion.md#")
    assert "db_pool_exhaustion" in refs[0].title and refs[0].snippet


async def test_chunks_start_without_embeddings_and_can_be_filled(repo: IncidentRepo) -> None:
    emb = BagOfWordsEmbedder()
    missing = await repo.chunks_missing_embedding()
    assert len(missing) >= 10
    vecs = await emb.embed_documents([t for _, t in missing])
    await repo.set_chunk_embeddings({i: v for (i, _), v in zip(missing, vecs, strict=True)})
    assert await repo.chunks_missing_embedding() == []
    hits = await repo.search_runbooks_by_vector(
        await emb.embed_query("orders-svc timeout acquiring connection pool"), limit=3)
    assert hits[0].ref.startswith("runbooks/db-pool-exhaustion.md#")
    assert 0 < hits[0].score <= 1


async def test_reloading_unchanged_runbooks_keeps_their_embeddings(repo: IncidentRepo) -> None:
    from tests.integration.conftest import RUNBOOKS
    emb = BagOfWordsEmbedder()
    missing = await repo.chunks_missing_embedding()
    vecs = await emb.embed_documents([t for _, t in missing])
    await repo.set_chunk_embeddings({i: v for (i, _), v in zip(missing, vecs, strict=True)})
    await repo.load_runbooks(RUNBOOKS)
    assert await repo.chunks_missing_embedding() == []


async def test_only_resolved_incidents_with_a_cause_get_embedded(repo: IncidentRepo) -> None:
    emb = BagOfWordsEmbedder()
    for n in ("inc-1", "inc-2"):
        await repo.create(_incident(n))
    inc1 = _incident("inc-1").model_copy(update={"status": IncidentStatus.resolved})
    await repo.save_outcome(inc1, state={}, report="r", failure_mode="bad_deploy",
                            root_cause="bad deploy of orders-svc", summary="rolled back",
                            action="rollback_service")
    missing = await repo.incidents_missing_embedding()
    assert [i for i, _ in missing] == ["inc-1"]
    vecs = await emb.embed_documents([t for _, t in missing])
    await repo.set_incident_embeddings({"inc-1": vecs[0]})
    hits = await repo.search_past_incidents_by_vector(
        await emb.embed_query("deploy errors orders-svc"), service="orders-svc", limit=3)
    assert [h.ref for h in hits] == ["incident:inc-1"]
    other = await repo.search_past_incidents_by_vector(
        await emb.embed_query("deploy errors"), service="payments-svc", limit=3)
    assert other == []


async def test_html_pdf_and_text_documents_are_searchable(repo: IncidentRepo) -> None:
    from pathlib import Path
    await repo.load_runbooks(Path("samples/knowledge"))
    html = await repo.search_runbooks("refund worker lost its lock", limit=1)
    assert html[0].ref.startswith("runbooks/refund-queue-stuck.html#")
    pdf = await repo.search_runbooks("stale search results shard reindex", limit=1)
    assert pdf[0].ref.startswith("runbooks/search-reindex-guide.pdf#")
    txt = await repo.search_runbooks("restart one instance at a time health check", limit=1)
    assert txt[0].ref.startswith("runbooks/restart-notes.txt#")
