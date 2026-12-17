"""Pruebas de la persistencia contra un PostgreSQL real (el CMS usa la versión 17).

Necesitan `ILLAPA_TEST_DATABASE_URL`: un rol que pueda crear bases, p. ej.
`postgresql://postgres@localhost:5432/postgres`. Cada prueba usa una base nueva y la borra.
Sin la variable, se omiten.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any, cast

import psycopg
import pytest
from langchain_core.messages import HumanMessage
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

from illapa_agent.orchestrator import build_orchestrator
from illapa_agent.persistence import ConversationNotFound, Persistence
from illapa_agent.persistence.store import CONNECTION_KWARGS
from illapa_agent.shared.config import Settings
from illapa_agent.shared.module import ModuleContext
from tests.conftest import EchoModule, StubLLM

ADMIN_URL = os.environ.get("ILLAPA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="ILLAPA_TEST_DATABASE_URL no definida")

EDITOR = 1
OTHER_EDITOR = 2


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
    p = await _open(database_url)
    await p.setup()
    try:
        yield p
    finally:
        await p.pool.close()


def _app(p: Persistence, settings: Settings) -> Any:
    ctx = ModuleContext(settings=settings, llm=cast(Any, StubLLM("catalog")))
    return build_orchestrator(ctx, [EchoModule("catalog")], checkpointer=p.checkpointer)


async def _tables(p: Persistence) -> set[str]:
    async with p.pool.connection() as conn:
        cur = await conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        return {r["tablename"] for r in await cur.fetchall()}


async def test_setup_crea_el_esquema_y_es_idempotente(persistence: Persistence) -> None:
    await persistence.setup()
    await asyncio.gather(persistence.setup(), persistence.setup())

    assert {
        "agent_threads",
        "agent_schema_migrations",
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
    } <= await _tables(persistence)
    async with persistence.pool.connection() as conn:
        cur = await conn.execute("SELECT v FROM agent_schema_migrations ORDER BY v")
        assert [r["v"] for r in await cur.fetchall()] == [0]
        cur = await conn.execute(
            "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'agent_threads' ORDER BY ordinal_position"
        )
        columns = [
            (r["column_name"], r["data_type"], r["is_nullable"]) for r in await cur.fetchall()
        ]
    assert columns == [
        ("thread_id", "uuid", "NO"),
        ("user_id", "integer", "NO"),
        ("created_at", "timestamp with time zone", "NO"),
    ]


async def test_crear_y_listar_conversaciones_por_usuario(persistence: Persistence) -> None:
    a = await persistence.start_conversation(EDITOR)
    b = await persistence.start_conversation(EDITOR)
    other = await persistence.start_conversation(OTHER_EDITOR)

    assert a.user_id == EDITOR and isinstance(a.thread_id, uuid.UUID)
    assert len({a.thread_id, b.thread_id, other.thread_id}) == 3

    mine = await persistence.threads.list_for_user(EDITOR)
    assert {t.thread_id for t in mine} == {a.thread_id, b.thread_id}
    assert mine == sorted(mine, key=lambda t: t.created_at, reverse=True)
    assert [t.thread_id for t in await persistence.threads.list_for_user(OTHER_EDITOR)] == [
        other.thread_id
    ]
    assert len(await persistence.threads.list_for_user(EDITOR, limit=1)) == 1
    assert await persistence.threads.list_for_user(99) == []


async def test_la_conversacion_continua_tras_reabrir_la_conexion(
    database_url: str, persistence: Persistence, settings: Settings
) -> None:
    thread = await persistence.start_conversation(EDITOR)
    config = await persistence.config_for(thread.thread_id, EDITOR)
    await _app(persistence, settings).ainvoke({"messages": [HumanMessage("Hola, soy Ana")]}, config)
    await persistence.pool.close()

    # Otro proceso (nuevo pool, nuevo grafo) retoma la misma conversación desde la base.
    reopened = await _open(database_url)
    try:
        config = await reopened.config_for(str(thread.thread_id), EDITOR)
        app = _app(reopened, settings)
        state = await app.aget_state(config)
        assert [m.content for m in state.values["messages"]] == [
            "Hola, soy Ana",
            "respuesta de catalog",
        ]

        result = await app.ainvoke({"messages": [HumanMessage("¿Tours en Cusco?")]}, config)
        assert [m.content for m in result["messages"]] == [
            "Hola, soy Ana",
            "respuesta de catalog",
            "¿Tours en Cusco?",
            "respuesta de catalog",
        ]
        history = [s async for s in app.aget_state_history(config)]
        assert len(history) > 2
    finally:
        await reopened.pool.close()


async def test_las_conversaciones_no_se_mezclan(
    persistence: Persistence, settings: Settings
) -> None:
    app = _app(persistence, settings)
    a = await persistence.start_conversation(EDITOR)
    b = await persistence.start_conversation(EDITOR)
    await app.ainvoke(
        {"messages": [HumanMessage("uno")]}, await persistence.config_for(a.thread_id, EDITOR)
    )
    await app.ainvoke(
        {"messages": [HumanMessage("dos")]}, await persistence.config_for(b.thread_id, EDITOR)
    )

    state_b = await app.aget_state(await persistence.config_for(b.thread_id, EDITOR))
    assert state_b.values["messages"][0].content == "dos"
    assert len(state_b.values["messages"]) == 2


async def test_un_usuario_no_accede_a_conversaciones_ajenas(persistence: Persistence) -> None:
    thread = await persistence.start_conversation(EDITOR)

    for attempt in (
        persistence.config_for(thread.thread_id, OTHER_EDITOR),
        persistence.config_for(uuid.uuid4(), EDITOR),
        persistence.config_for("no-es-un-uuid", EDITOR),
        persistence.delete_conversation(thread.thread_id, OTHER_EDITOR),
    ):
        with pytest.raises(ConversationNotFound):
            await attempt

    assert await persistence.threads.get(thread.thread_id, EDITOR) == thread


async def test_borrar_elimina_conversacion_y_checkpoints(
    persistence: Persistence, settings: Settings
) -> None:
    app = _app(persistence, settings)
    keep = await persistence.start_conversation(EDITOR)
    drop = await persistence.start_conversation(EDITOR)
    for t in (keep, drop):
        await app.ainvoke(
            {"messages": [HumanMessage("hola")]}, await persistence.config_for(t.thread_id, EDITOR)
        )

    await persistence.delete_conversation(drop.thread_id, EDITOR)

    with pytest.raises(ConversationNotFound):
        await persistence.config_for(drop.thread_id, EDITOR)
    async with persistence.pool.connection() as conn:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            cur = await conn.execute(
                sql.SQL("SELECT count(*) AS n FROM {} WHERE thread_id = %s").format(
                    sql.Identifier(table)
                ),
                (str(drop.thread_id),),
            )
            row = await cur.fetchone()
            assert row is not None and row["n"] == 0, table
    state = await app.aget_state(await persistence.config_for(keep.thread_id, EDITOR))
    assert len(state.values["messages"]) == 2


@pytest.mark.parametrize("bad", [0, -5, True, "1", 1.0, None])
async def test_user_id_invalido(persistence: Persistence, bad: Any) -> None:
    with pytest.raises(ValueError):
        await persistence.start_conversation(bad)


async def test_la_base_rechaza_user_id_invalido(persistence: Persistence) -> None:
    async with persistence.pool.connection() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            await conn.execute("INSERT INTO agent_threads (user_id) VALUES (0)")
        with pytest.raises(psycopg.errors.NotNullViolation):
            await conn.execute("INSERT INTO agent_threads (user_id) VALUES (NULL)")
