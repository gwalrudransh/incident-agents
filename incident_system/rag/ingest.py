"""Read a knowledge document (markdown, plain text, HTML or PDF) into a title and markdown body,
so the chunker and the search index treat every source the same way."""

import re
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

SUPPORTED = frozenset({".md", ".txt", ".html", ".htm", ".pdf"})
_SKIP = {"script", "style", "head", "noscript"}
_BLOCK = {"p", "div", "li", "br", "tr", "ul", "ol", "table", "section", "article"}


class _Html(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.out: list[str] = []
        self._skip = 0
        self._in_title = False
        self._heading = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        elif tag in _SKIP:
            self._skip += 1
        elif tag in {"h1", "h2", "h3", "h4"}:
            self._heading = int(tag[1])
            self.out.append("\n\n## " if tag != "h1" else "\n\n# ")
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in {"h1", "h2", "h3", "h4"}:
            self._heading = 0
            self.out.append("\n")
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.out.append(data)


def _html(text: str, fallback: str) -> tuple[str, str]:
    p = _Html()
    p.feed(text)
    body = re.sub(r"\n{3,}", "\n\n", "".join(p.out)).strip()
    title = p.title.strip()
    if not title:
        m = re.match(r"# (.+)", body)
        title = m.group(1).strip() if m else fallback
    return title, body


def _pdf(raw: bytes, name: str) -> tuple[str, str]:
    try:
        pages = [(pg.extract_text() or "") for pg in PdfReader(BytesIO(raw)).pages]
    except Exception as e:
        raise ValueError(f"could not read PDF {name}: {e}") from e
    lines = [ln.strip() for ln in "\n".join(pages).splitlines() if ln.strip()]
    if not lines:
        raise ValueError(f"PDF {name} has no extractable text (scanned images need OCR)")
    return lines[0], "\n\n".join(lines[1:]) if len(lines) > 1 else lines[0]


def read_document(path: Path) -> tuple[str, str]:
    """Return (title, markdown body). Raises ValueError for unsupported or unreadable files."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"unsupported file type {suffix!r}: {path.name}")
    if suffix == ".pdf":
        return _pdf(path.read_bytes(), path.name)
    text = path.read_text(errors="replace")
    if suffix in {".html", ".htm"}:
        return _html(text, path.stem)
    first = next((ln for ln in text.splitlines() if ln.strip()), path.stem)
    return first.lstrip("# ").strip(), text
