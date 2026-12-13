"""Measure search quality: keyword vs vector vs hybrid over labelled queries.

    uv run python -m eval.run_retrieval            # needs Postgres with pgvector
"""

import argparse
import asyncio
import os
from pathlib import Path
from typing import Any

import yaml

from eval.retrieval_metrics import dedupe_in_order, retrieval_metrics
from incident_system.db.repo import IncidentRepo, create_engine_and_session, init_schema
from incident_system.rag.embedder import FastEmbedder
from incident_system.rag.retriever import KnowledgeIndex, RetrievalMode, Retriever

HERE = Path(__file__).parent
RUNBOOKS = HERE.parent / "runbooks"
MODES: list[RetrievalMode] = ["keyword", "vector", "hybrid"]


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--database-url", default=os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://incident:incident@localhost:5432/incident"))
    p.add_argument("--reset", action="store_true", help="drop and recreate the schema first")
    a = p.parse_args()
    queries: list[dict[str, Any]] = yaml.safe_load(
        (HERE / "retrieval" / "queries.yaml").read_text())
    engine, session = create_engine_and_session(a.database_url)
    if a.reset:
        from sqlalchemy import text
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    await init_schema(engine)
    repo = IncidentRepo(session)
    await repo.load_runbooks(RUNBOOKS)
    embedder = FastEmbedder()
    indexed = await KnowledgeIndex(repo, embedder).sync()
    print(f"{len(queries)} queries, {indexed} chunks embedded this run")

    expected = [str(q["expected"]) for q in queries]
    rows: dict[str, dict[str, float]] = {}
    misses: dict[str, list[str]] = {}
    for mode in MODES:
        retriever = Retriever(repo, embedder, mode)
        ranked: list[list[str]] = []
        for q in queries:
            found = await retriever.search_runbooks(str(q["query"]), 10)
            ranked.append(dedupe_in_order([r.ref for r in found]))
        rows[mode] = retrieval_metrics(ranked, expected)
        misses[mode] = [str(q["query"]) for q, got in zip(queries, ranked, strict=True)
                        if not got or got[0] != q["expected"]]
    lines = [f"# Retrieval results ({len(queries)} labelled queries, "
             f"{len(list(RUNBOOKS.glob('*.md')))} runbooks)", "",
             "| Search | hit@1 | hit@3 | MRR |", "|---|---|---|---|"]
    lines += [f"| {m} | {r['hit@1']:.0%} | {r['hit@3']:.0%} | {r['mrr']:.2f} |"
              for m, r in rows.items()]
    lines += ["", "## Queries where the top result was wrong", ""]
    for m in MODES:
        lines += [f"**{m}** ({len(misses[m])})", ""] + [f"- {q}" for q in misses[m][:12]] + [""]
    out = "\n".join(lines) + "\n"
    (HERE / "retrieval" / "results.md").write_text(out)
    print(out)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
