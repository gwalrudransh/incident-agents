"""FastAPI app: wiring for production (lifespan) or a ready-made Container (tests)."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from incident_system.api.events import EventBus
from incident_system.api.runner import IncidentRunner
from incident_system.auth.service import AuthService
from incident_system.config import Settings, get_settings
from incident_system.db.repo import (
    IncidentRepo,
    PostgresAudit,
    PostgresLLMSink,
    create_engine_and_session,
)
from incident_system.graph.build import build_graph
from incident_system.graph.deps import AgentDeps
from incident_system.llm.factory import get_llm
from incident_system.notify.service import (
    LogNotifier,
    NotificationService,
    Notifier,
    SlackNotifier,
)
from incident_system.rag.embedder import FastEmbedder
from incident_system.rag.rerank import FastReranker
from incident_system.rag.retriever import KnowledgeIndex, Retriever
from incident_system.tools.knowledge import build_knowledge_tools
from incident_system.tools.remediation import build_write_tools
from incident_system.tools.runner import ToolRunner
from incident_system.tools.telemetry import build_read_tools

log = logging.getLogger(__name__)
RUNBOOKS = Path(__file__).parents[2] / "runbooks"


@dataclass
class Container:
    repo: IncidentRepo
    runner: IncidentRunner
    bus: EventBus
    http: httpx.AsyncClient
    settings: Settings
    index: KnowledgeIndex | None = None
    notify: NotificationService | None = None


async def build_container(settings: Settings, stack: AsyncExitStack) -> Container:
    engine, session = create_engine_and_session(settings.database_url)
    stack.push_async_callback(engine.dispose)
    # schema comes from `alembic upgrade head` (run by the container before the server)
    repo = IncidentRepo(session)
    await repo.load_runbooks(RUNBOOKS)
    http = await stack.enter_async_context(httpx.AsyncClient(timeout=10))
    pg_url = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
    saver = await stack.enter_async_context(AsyncPostgresSaver.from_conn_string(pg_url))
    await saver.setup()
    embedder = (FastEmbedder(settings.embedding_model)
                if settings.retrieval_mode != "keyword" else None)
    index = KnowledgeIndex(repo, embedder) if embedder else None
    reranker = FastReranker(settings.rerank_model) if embedder and settings.rerank_model else None
    retriever = Retriever(repo, embedder, settings.retrieval_mode, reranker)
    tools = ToolRunner(
        build_read_tools(settings, http) + build_write_tools(settings, http)
        + build_knowledge_tools(retriever), PostgresAudit(repo))
    deps = AgentDeps(llm=get_llm(settings, PostgresLLMSink(repo)), tools=tools, repo=repo,
                     settings=settings, now=lambda: datetime.now(UTC))
    bus = EventBus()
    notifier: Notifier = (SlackNotifier(settings.slack_webhook_url.get_secret_value(), http)
                          if settings.slack_webhook_url else LogNotifier())
    notify = NotificationService(repo, notifier, settings, lambda: datetime.now(UTC))
    runner = IncidentRunner(build_graph(deps, saver), repo, bus, index=index, notify=notify)
    return Container(repo=repo, runner=runner, bus=bus, http=http, settings=settings, index=index,
                     notify=notify)


async def escalation_loop(notify: NotificationService, every_s: int) -> None:
    """Re-check unacknowledged incidents; derived from the database, so a restart loses nothing."""
    while True:
        await asyncio.sleep(every_s)
        try:
            await notify.escalate_due()
        except Exception:
            log.exception("escalation check failed")


def create_app(container: Container | None = None) -> FastAPI:
    from incident_system.api import routes_alerts, routes_auth, routes_incidents, routes_ops

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            c = container or await build_container(get_settings(), stack)
            app.state.container = c
            app.state.auth = AuthService(c.repo, c.settings)
            if container is None:
                if c.index is not None:  # first start downloads the model: don't hold up startup
                    stack.callback(asyncio.ensure_future(c.index.sync()).cancel)
                await c.runner.resume_unfinished()
                if c.notify is not None:
                    stack.callback(asyncio.ensure_future(escalation_loop(
                        c.notify, c.settings.escalation_poll_seconds)).cancel)
            yield
            await c.runner.wait_idle()

    app = FastAPI(title="Autonomous IT Incident Management", lifespan=lifespan)
    if container is not None:
        app.state.container = container
        app.state.auth = AuthService(container.repo, container.settings)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])
    app.include_router(routes_auth.router)
    app.include_router(routes_alerts.router)
    app.include_router(routes_incidents.router)
    app.include_router(routes_ops.router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        await routes_incidents.container_of(app).repo.ping()
        return {"status": "ok"}

    return app
