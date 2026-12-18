"""Base de datos de prueba para las pruebas de integración con PostgreSQL.

Necesitan `ILLAPA_TEST_DATABASE_URL`: un rol que pueda crear bases, p. ej.
`postgresql://postgres@localhost:5432/postgres`. Cada prueba usa una base nueva y la borra.
"""

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

from illapa_agent.persistence import Persistence
from illapa_agent.persistence.store import CONNECTION_KWARGS

ADMIN_URL = os.environ.get("ILLAPA_TEST_DATABASE_URL")


async def open_persistence_at(url: str) -> Persistence:
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        url, min_size=1, max_size=4, kwargs=CONNECTION_KWARGS, open=False
    )
    await pool.open(wait=True)
    return Persistence(pool)


@pytest.fixture
def database_url() -> Iterator[str]:
    assert ADMIN_URL
    name = f"illapa_agent_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(ADMIN_URL, dbname=name)
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


async def _open(url: str) -> Persistence:
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        url, min_size=1, max_size=4, kwargs=CONNECTION_KWARGS, open=False
    )
    await pool.open(wait=True)
    return Persistence(pool)


@pytest.fixture
async def persistence(database_url: str) -> AsyncIterator[Persistence]:
    p = await open_persistence_at(database_url)
    await p.setup()
    try:
        yield p
    finally:
        await p.pool.close()
