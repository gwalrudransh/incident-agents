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
        return _windows(slug, title, body)
    return [Chunk(id=f"{slug}#{_anchor(h)}", slug=slug, heading=h, text=t,
                  embed_text=f"{title}\n{h}\n{t}") for h, t in sections if t]


WINDOW = 800  # characters; plain text and PDFs have no headings to split on


def _windows(slug: str, title: str, body: str) -> list[Chunk]:
    """Pack paragraphs into windows of about WINDOW characters (long paragraphs are cut)."""
    pieces: list[str] = []
    for para in (p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()):
        pieces += [para[i:i + WINDOW] for i in range(0, len(para), WINDOW)]
    groups: list[str] = []
    for piece in pieces:
        if groups and len(groups[-1]) + len(piece) + 2 <= WINDOW:
            groups[-1] += "\n\n" + piece
        else:
            groups.append(piece)
    if len(groups) <= 1:  # short document: one chunk, named after the title
        return [Chunk(id=f"{slug}#{_anchor(title)}", slug=slug, heading=title, text=t,
                      embed_text=f"{title}\n{t}") for t in groups]
    return [Chunk(id=f"{slug}#part-{n}", slug=slug, heading=f"part {n}", text=t,
                  embed_text=f"{title}\n{t}") for n, t in enumerate(groups, 1)]
