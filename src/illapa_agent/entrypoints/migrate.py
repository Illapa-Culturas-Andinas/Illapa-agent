import asyncio
import sys


async def _migrate() -> None:
    from illapa_agent.persistence import open_persistence
    from illapa_agent.shared.config import get_settings

    async with open_persistence(get_settings()) as persistence:
        await persistence.setup()


def main() -> None:
    """Crea o actualiza el esquema del agente: `uv run illapa-agent-migrate`. Idempotente."""
    if sys.platform == "win32":  # psycopg async no funciona con el bucle Proactor
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_migrate())
    print("Esquema del agente al día.")
