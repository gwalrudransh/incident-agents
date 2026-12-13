"""Second-stage ranking: a cross-encoder reads the query and each candidate together, which is
slower than comparing vectors but better at picking the single best match."""

import asyncio
from typing import Any, Protocol


class Reranker(Protocol):
    async def score(self, query: str, texts: list[str]) -> list[float]: ...


class FastReranker:
    """A small ONNX cross-encoder through fastembed. Loads on first use."""

    def __init__(self, model_name: str = "jinaai/jina-reranker-v1-tiny-en") -> None:
        self._name = model_name
        self._model: Any = None
        self._lock = asyncio.Lock()

    async def score(self, query: str, texts: list[str]) -> list[float]:
        async with self._lock:
            if self._model is None:
                from fastembed.rerank.cross_encoder import (  # pyright: ignore
                    TextCrossEncoder,
                )
                self._model = await asyncio.to_thread(TextCrossEncoder, self._name)
        model = self._model
        return await asyncio.to_thread(lambda: [float(s) for s in model.rerank(query, texts)])
