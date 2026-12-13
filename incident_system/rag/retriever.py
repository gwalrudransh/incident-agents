"""Search runbooks and past incidents by keyword, by meaning, or both, and keep the vectors
up to date. If the embedding model is unavailable, search quietly falls back to keywords."""

import logging
import math
from typing import Literal, Protocol

from incident_system.models import Reference
from incident_system.rag.embedder import Embedder
from incident_system.rag.fusion import reciprocal_rank_fusion
from incident_system.rag.guard import screen_references
from incident_system.rag.rerank import Reranker

log = logging.getLogger(__name__)

RetrievalMode = Literal["keyword", "vector", "hybrid"]
RRF_K = 60
POOL = 12  # candidates taken from each search before fusing


class SearchRepo(Protocol):
    async def search_runbooks(self, query: str, limit: int = 3) -> list[Reference]: ...
    async def search_runbooks_by_vector(self, vec: list[float], limit: int = 3
                                        ) -> list[Reference]: ...
    async def search_past_incidents(self, query: str, service: str | None = None,
                                    limit: int = 3) -> list[Reference]: ...
    async def search_past_incidents_by_vector(self, vec: list[float], service: str | None = None,
                                              limit: int = 3) -> list[Reference]: ...


class IndexRepo(Protocol):
    async def chunks_missing_embedding(self) -> list[tuple[str, str]]: ...
    async def set_chunk_embeddings(self, vectors: dict[str, list[float]]) -> None: ...
    async def incidents_missing_embedding(self) -> list[tuple[str, str]]: ...
    async def set_incident_embeddings(self, vectors: dict[str, list[float]]) -> None: ...


def _fuse(keyword: list[Reference], vector: list[Reference], limit: int) -> list[Reference]:
    by_id = {r.id: r for r in [*vector, *keyword]}
    fused = reciprocal_rank_fusion([[r.id for r in keyword], [r.id for r in vector]], RRF_K)
    best = 2.0 / (RRF_K + 1)  # first place in both lists: scores read as 0..1
    return [by_id[i].model_copy(update={"score": min(1.0, s / best)}) for i, s in fused[:limit]]


class Retriever:
    def __init__(self, repo: SearchRepo, embedder: Embedder | None,
                 mode: RetrievalMode = "hybrid", reranker: Reranker | None = None) -> None:
        self._repo, self._embedder, self._mode = repo, embedder, mode
        self._reranker = reranker

    async def _rerank(self, query: str, fused: list[Reference], limit: int) -> list[Reference]:
        """Re-sort the fused candidates with the cross-encoder; keep fused order if it fails."""
        if self._reranker is None or len(fused) < 2:
            return fused[:limit]
        try:
            raw = await self._reranker.score(query, [f"{r.title}\n{r.snippet}" for r in fused])
        except Exception:
            log.warning("reranking failed; keeping the fused order", exc_info=True)
            return fused[:limit]
        scored = sorted(zip(fused, raw, strict=True), key=lambda p: p[1], reverse=True)
        return [r.model_copy(update={"score": 1.0 / (1.0 + math.exp(-s))})
                for r, s in scored[:limit]]

    async def _vector(self, query: str) -> list[float] | None:
        if self._embedder is None or self._mode == "keyword":
            return None
        try:
            return await self._embedder.embed_query(query)
        except Exception:
            log.warning("embedding failed; using keyword search", exc_info=True)
            return None

    async def search_runbooks(self, query: str, limit: int = 3) -> list[Reference]:
        return screen_references(await self._runbooks(query, limit))

    async def _runbooks(self, query: str, limit: int) -> list[Reference]:
        vec = await self._vector(query)
        if vec is None:
            return await self._repo.search_runbooks(query, limit)
        found = await self._repo.search_runbooks_by_vector(vec, POOL)
        if self._mode == "vector":
            return found[:limit]
        fused = _fuse(await self._repo.search_runbooks(query, POOL), found, POOL)
        return await self._rerank(query, fused, limit)

    async def search_past_incidents(self, query: str, service: str | None = None,
                                    limit: int = 3) -> list[Reference]:
        return screen_references(await self._incidents(query, service, limit))

    async def _incidents(self, query: str, service: str | None,
                         limit: int) -> list[Reference]:
        vec = await self._vector(query)
        if vec is None:
            return await self._repo.search_past_incidents(query, service, limit)
        found = await self._repo.search_past_incidents_by_vector(vec, service, POOL)
        if self._mode == "vector":
            return found[:limit]
        fused = _fuse(await self._repo.search_past_incidents(query, service, POOL), found, POOL)
        return await self._rerank(query, fused, limit)


class KnowledgeIndex:
    """Embeds runbook sections and resolved incidents that don't have a vector yet."""

    def __init__(self, repo: IndexRepo, embedder: Embedder) -> None:
        self._repo, self._embedder = repo, embedder

    async def sync(self) -> int:
        done = 0
        try:
            chunks = await self._repo.chunks_missing_embedding()
            if chunks:
                vecs = await self._embedder.embed_documents([t for _, t in chunks])
                await self._repo.set_chunk_embeddings(
                    {i: v for (i, _), v in zip(chunks, vecs, strict=True)})
                done += len(chunks)
            incidents = await self._repo.incidents_missing_embedding()
            if incidents:
                vecs = await self._embedder.embed_documents([t for _, t in incidents])
                await self._repo.set_incident_embeddings(
                    {i: v for (i, _), v in zip(incidents, vecs, strict=True)})
                done += len(incidents)
        except Exception:
            log.warning("indexing failed; search keeps using keywords", exc_info=True)
        return done
