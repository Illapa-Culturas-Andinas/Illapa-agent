from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


class ConversationNotFound(LookupError):
    """La conversación no existe o pertenece a otro usuario.

    Ambos casos dan el mismo error para no revelar si un `thread_id` ajeno existe.
    """

    def __init__(self, thread_id: UUID | str) -> None:
        super().__init__(f"Conversación no encontrada: {thread_id}")
        self.thread_id = thread_id


@dataclass(frozen=True)
class ConversationThread:
    thread_id: UUID
    user_id: int
    created_at: datetime


def _validate_user_id(user_id: int) -> int:
    # bool es subclase de int: se rechaza explícitamente.
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError(
            f"user_id debe ser el id (entero positivo) del usuario del CMS: {user_id!r}"
        )
    return user_id


def _to_uuid(thread_id: UUID | str) -> UUID | None:
    if isinstance(thread_id, UUID):
        return thread_id
    try:
        return UUID(thread_id)
    except (ValueError, TypeError, AttributeError):
        return None


def _row(row: dict[str, Any]) -> ConversationThread:
    return ConversationThread(
        thread_id=row["thread_id"], user_id=row["user_id"], created_at=row["created_at"]
    )


class ConversationThreads:
    """Tabla `agent_threads`: qué usuario del CMS es dueño de cada conversación."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def create(self, user_id: int) -> ConversationThread:
        user_id = _validate_user_id(user_id)
        async with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "INSERT INTO agent_threads (user_id) VALUES (%s) "
                "RETURNING thread_id, user_id, created_at",
                (user_id,),
            )
            row = await cur.fetchone()
        assert row is not None
        return _row(row)

    async def get(self, thread_id: UUID | str, user_id: int) -> ConversationThread:
        """Devuelve la conversación solo si pertenece a `user_id`."""
        user_id = _validate_user_id(user_id)
        tid = _to_uuid(thread_id)
        if tid is None:
            raise ConversationNotFound(thread_id)
        async with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT thread_id, user_id, created_at FROM agent_threads "
                "WHERE thread_id = %s AND user_id = %s",
                (tid, user_id),
            )
            row = await cur.fetchone()
        if row is None:
            raise ConversationNotFound(thread_id)
        return _row(row)

    async def list_for_user(
        self, user_id: int, *, limit: int = 50, offset: int = 0
    ) -> list[ConversationThread]:
        """Conversaciones del usuario, de la más reciente a la más antigua."""
        user_id = _validate_user_id(user_id)
        if limit <= 0 or offset < 0:
            raise ValueError("limit debe ser positivo y offset no negativo")
        async with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT thread_id, user_id, created_at FROM agent_threads "
                "WHERE user_id = %s ORDER BY created_at DESC, thread_id LIMIT %s OFFSET %s",
                (user_id, limit, offset),
            )
            rows = await cur.fetchall()
        return [_row(r) for r in rows]

    async def delete(self, thread_id: UUID | str, user_id: int) -> None:
        """Borra el registro de la conversación (los checkpoints los borra `Persistence`)."""
        user_id = _validate_user_id(user_id)
        tid = _to_uuid(thread_id)
        if tid is None:
            raise ConversationNotFound(thread_id)
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM agent_threads WHERE thread_id = %s AND user_id = %s",
                (tid, user_id),
            )
            if cur.rowcount == 0:
                raise ConversationNotFound(thread_id)
