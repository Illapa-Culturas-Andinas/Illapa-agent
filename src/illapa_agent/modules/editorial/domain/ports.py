from typing import Any, Protocol

from illapa_agent.modules.editorial.domain.models import Page, PageSummary


class PagesRepository(Protocol):
    """Páginas del CMS, leídas y escritas con la sesión del editor (`token`)."""

    async def search(self, query: str, *, token: str, limit: int = 10) -> list[PageSummary]: ...

    async def get(self, page_id: int, *, token: str) -> Page:
        """Última versión de la página, incluido su borrador si lo tiene."""
        ...

    async def get_schema(self, *, token: str) -> dict[str, Any]:
        """Esquema de las páginas (`GET /api/assistant/schema` del CMS)."""
        ...

    async def save_draft(self, page_id: int, changes: dict[str, Any], *, token: str) -> Page:
        """Guarda `changes` como borrador: la versión publicada no cambia."""
        ...
