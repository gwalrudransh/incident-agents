"""A deterministic embedder for plumbing tests: hashed bag of words, no model download."""

import hashlib
import math
import re
from collections.abc import Sequence

from incident_system.db.models import EMBEDDING_DIM


def _vec(text: str) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    for w in re.findall(r"[a-z0-9]{3,}", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % EMBEDDING_DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class BagOfWordsEmbedder:
    def __init__(self) -> None:
        self.calls = 0

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        return [_vec(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        return _vec(text)


class BrokenEmbedder:
    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise RuntimeError("model not available")

    async def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("model not available")
