from pathlib import Path

import pytest

from incident_system.rag.chunking import chunk_markdown
from incident_system.rag.ingest import SUPPORTED, read_document
from tests.pdf_fixture import make_text_pdf

HTML = """<html><head><title>Payments wiki: refund queue stuck</title>
<style>body{color:red}</style><script>alert('x')</script></head>
<body><h1>Refund queue stuck</h1><p>Refunds stop when the worker loses its lock.</p>
<h2>Check</h2><p>Look at the <b>lock age</b> in the dashboard.</p>
<h2>Fix</h2><ul><li>Release the lock</li><li>Restart the worker</li></ul></body></html>"""


def test_markdown_keeps_its_title(tmp_path: Path) -> None:
    f = tmp_path / "a.md"
    f.write_text("# Disk full\n\n## Check\nrun df\n")
    title, body = read_document(f)
    assert title == "Disk full"
    assert "## Check" in body


def test_text_file_title_is_first_line(tmp_path: Path) -> None:
    f = tmp_path / "notes.txt"
    f.write_text("Restart procedure\n\nStop the worker, then start it.\n")
    title, body = read_document(f)
    assert title == "Restart procedure"
    assert "Stop the worker" in body


def test_html_becomes_markdown_without_scripts_or_styles(tmp_path: Path) -> None:
    f = tmp_path / "wiki.html"
    f.write_text(HTML)
    title, body = read_document(f)
    assert title == "Payments wiki: refund queue stuck"
    assert "## Check" in body and "## Fix" in body
    assert "Release the lock" in body and "lock age" in body
    assert "alert(" not in body and "color:red" not in body and "<b>" not in body


def test_pdf_text_is_extracted(tmp_path: Path) -> None:
    f = tmp_path / "guide.pdf"
    f.write_bytes(make_text_pdf("Search index rebuild guide", ["Rebuild one shard.",
                                                       "Wait for green."]))
    title, body = read_document(f)
    assert title == "Search index rebuild guide"
    assert "Rebuild one shard." in body and "Wait for green." in body


def test_corrupt_pdf_raises_a_clear_error(tmp_path: Path) -> None:
    f = tmp_path / "bad.pdf"
    f.write_bytes(b"not a pdf")
    with pytest.raises(ValueError, match="bad.pdf"):
        read_document(f)


def test_unsupported_type_is_rejected(tmp_path: Path) -> None:
    f = tmp_path / "x.exe"
    f.write_bytes(b"MZ")
    with pytest.raises(ValueError, match="unsupported"):
        read_document(f)
    assert ".pdf" in SUPPORTED and ".exe" not in SUPPORTED


def test_long_headingless_text_is_split_into_windows() -> None:
    body = "\n\n".join(f"Paragraph {i}. " + "word " * 60 for i in range(12))
    chunks = chunk_markdown("runbooks/notes.txt", "Notes", body)
    assert len(chunks) > 1
    assert all(len(c.text) <= 1000 for c in chunks)
    assert len({c.id for c in chunks}) == len(chunks)
    assert "Paragraph 0." in chunks[0].text and "Paragraph 11." in chunks[-1].text


def test_sample_documents_load() -> None:
    for name in ("refund-queue-stuck.html", "search-reindex-guide.pdf", "restart-notes.txt"):
        title, body = read_document(Path("samples/knowledge") / name)
        assert title and len(body) > 100, name
