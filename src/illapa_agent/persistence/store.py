from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from illapa_agent.persistence.schema import MIGRATION_LOCK_KEY, MIGRATIONS, MIGRATIONS_TABLE
from illapa_agent.persistence.threads import ConversationThread, ConversationThreads
from illapa_agent.shared.config import Settings

# Lo que exige AsyncPostgresSaver de cada conexión: autocommit (sus migraciones usan
# CREATE INDEX CONCURRENTLY), sin sentencias preparadas (compatible con PgBouncer) y filas dict.
CONNECTION_KWARGS = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}


class Persistence:
    """Capa de persistencia del agente sobre PostgreSQL.

    - `checkpointer`: estado de cada conversación (checkpoints de LangGraph), por `thread_id`.
    - `threads`: dueño de cada conversación (usuario del CMS).

    El acceso a una conversación pasa siempre por `config_for`, que comprueba el dueño antes
    de entregar la configuración con la que el grafo lee y escribe sus checkpoints.
    """

    def __init__(self, pool: AsyncConnectionPool[AsyncConnection[DictRow]]) -> None:
        self.pool = pool
        self.checkpointer = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
        self.threads = ConversationThreads(pool)

    async def setup(self) -> None:
        """Crea o actualiza el esquema (checkpoints y `agent_threads`). Idempotente.

        Requiere un rol con permiso para crear tablas en la base del agente. Un candado
        consultivo evita que dos procesos migren a la vez.
        """
        async with self.pool.connection() as conn:
            await conn.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK_KEY,))
            try:
                await AsyncPostgresSaver(conn).setup()  # type: ignore[arg-type]
                await conn.execute(MIGRATIONS_TABLE)
                cur = await conn.execute(
                    "SELECT coalesce(max(v), -1) AS v FROM agent_schema_migrations"
                )
                row = await cur.fetchone()
                current = row["v"] if row else -1
                for version in range(current + 1, len(MIGRATIONS)):
                    async with conn.transaction():
                        for statement in MIGRATIONS[version]:
                            await conn.execute(statement)
                        await conn.execute(
                            "INSERT INTO agent_schema_migrations (v) VALUES (%s)", (version,)
                        )
            finally:
                await conn.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK_KEY,))

    async def start_conversation(self, user_id: int) -> ConversationThread:
        return await self.threads.create(user_id)

    async def config_for(self, thread_id: UUID | str, user_id: int) -> RunnableConfig:
        """Configuración del grafo para una conversación del usuario.

        Lanza `ConversationNotFound` si no existe o es de otro usuario.
        """
        thread = await self.threads.get(thread_id, user_id)
        return {"configurable": {"thread_id": str(thread.thread_id)}}

    async def delete_conversation(self, thread_id: UUID | str, user_id: int) -> None:
        """Borra los checkpoints y el registro de la conversación del usuario.

        Primero los checkpoints: si el proceso cae a mitad, queda un registro sin historial
        (inofensivo y borrable de nuevo), nunca historial sin dueño.
        """
        thread = await self.threads.get(thread_id, user_id)
        await self.checkpointer.adelete_thread(str(thread.thread_id))
        await self.threads.delete(thread.thread_id, user_id)


def create_pool(settings: Settings) -> AsyncConnectionPool[AsyncConnection[DictRow]]:
    if settings.database_url is None:
        raise RuntimeError("Falta ILLAPA_DATABASE_URL para la persistencia del agente")
    return AsyncConnectionPool(
        settings.database_url.get_secret_value(),
        min_size=settings.database_pool_min_size,
        max_size=settings.database_pool_max_size,
        kwargs=CONNECTION_KWARGS,
        open=False,
    )


@asynccontextmanager
async def open_persistence(settings: Settings) -> AsyncIterator[Persistence]:
    """Abre el pool de conexiones y lo cierra al salir.

    No migra: el esquema se crea aparte con `illapa-agent-migrate` (o `Persistence.setup`).
    """
    pool = create_pool(settings)
    await pool.open(wait=True)
    try:
        yield Persistence(pool)
    finally:
        await pool.close()
