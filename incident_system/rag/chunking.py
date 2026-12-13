"""Split runbooks into section-sized chunks so a search returns the part that answers, not a
whole page."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    id: str  # "<runbook slug>#<section slug>"
    slug: str
    heading: str
    text: str
    embed_text: str  # runbook title + section: what the embedding model sees


def _anchor(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def chunk_markdown(slug: str, title: str, body: str) -> list[Chunk]:
    parts = re.split(r"^## +(.+)$", body, flags=re.MULTILINE)
    # parts = [preamble, heading1, text1, heading2, text2, ...]
    sections = [(parts[i], parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]
    if not sections:
        sections = [(title, body.strip())]
    return [Chunk(id=f"{slug}#{_anchor(h)}", slug=slug, heading=h, text=t,
                  embed_text=f"{title}\n{h}\n{t}") for h, t in sections if t]
