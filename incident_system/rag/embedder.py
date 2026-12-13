"""Turn text into vectors. The local model needs no API key and no network once downloaded."""

import asyncio
from collections.abc import Sequence
from typing import Any, Protocol

from incident_system.db.models import EMBEDDING_DIM


class Embedder(Protocol):
    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class FastEmbedder:
    """BAAI/bge-small-en-v1.5 through fastembed (ONNX, CPU). Loads on first use."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        self._name = model_name
        self._model: Any = None
        self._lock = asyncio.Lock()

    async def _load(self) -> Any:
        async with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding  # pyright: ignore[reportMissingTypeStubs]
                self._model = await asyncio.to_thread(TextEmbedding, self._name)
                dim = len(next(iter(self._model.embed(["dimension check"]))))
                if dim != EMBEDDING_DIM:
                    raise RuntimeError(f"{self._name} makes {dim}-dim vectors, schema has "
                                       f"{EMBEDDING_DIM}")
        return self._model

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        model = await self._load()
        out = await asyncio.to_thread(lambda: [v.tolist() for v in model.embed(list(texts))])
        return out

    async def embed_query(self, text: str) -> list[float]:
        model = await self._load()
        # bge models are trained to embed short questions with an instruction prefix
        return await asyncio.to_thread(lambda: next(iter(model.query_embed(text))).tolist())
