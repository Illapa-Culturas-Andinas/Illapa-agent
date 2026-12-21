"""Esquema propio del agente, junto a las tablas que crea el checkpointer de LangGraph.

`agent_threads` relaciona cada conversación (el `thread_id` de los checkpoints) con el usuario
del CMS que la abrió. El usuario vive en otra base (la del CMS, `users.id` serial), así que no
hay clave foránea: el agente guarda el id tal como lo entrega el CMS.

Cada migración se aplica una sola vez, en orden; su posición en la lista es su versión.
Para cambiar el esquema se añade una migración nueva al final, nunca se edita una aplicada.
"""

# Cada migración es una lista de sentencias: la conexión usa el protocolo extendido de
# PostgreSQL, que no admite varias sentencias en una misma ejecución.
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """
        CREATE TABLE IF NOT EXISTS agent_threads (
            thread_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id    integer NOT NULL CHECK (user_id > 0),
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS agent_threads_user_id_created_at_idx
            ON agent_threads (user_id, created_at DESC)
        """,
    ),
)

MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS agent_schema_migrations (
    v          integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""

# Serializa migraciones concurrentes (varias réplicas arrancando a la vez).
MIGRATION_LOCK_KEY = 7_300_417_001
