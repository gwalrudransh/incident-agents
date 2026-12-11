import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text

from incident_system.db.repo import IncidentRepo, create_engine_and_session, init_schema

DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://incident:incident@localhost:5432/incident"
)
RUNBOOKS = Path(__file__).parents[2] / "runbooks"


@pytest.fixture
async def repo() -> AsyncIterator[IncidentRepo]:
    engine, session = create_engine_and_session(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    await init_schema(engine)
    r = IncidentRepo(session)
    await r.load_runbooks(RUNBOOKS)
    yield r
    await engine.dispose()
