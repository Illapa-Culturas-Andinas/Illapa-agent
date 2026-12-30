from typing import Any, Protocol

from illapa_agent.modules.editorial.domain.models import (
    CreationOptions,
    NewPage,
    Page,
    PageResults,
    PageSearch,
)


class PagesRepository(Protocol):
    """Páginas del CMS, leídas y escritas con la sesión del editor (`token`)."""

    async def search(self, search: PageSearch, *, token: str, limit: int = 20) -> PageResults: ...

    async def get(self, page_id: int, *, token: str) -> Page:
        """Última versión de la página, incluido su borrador si lo tiene."""
        ...

    async def get_schema(self, *, token: str) -> dict[str, Any]:
        """Esquema de las páginas (`GET /api/assistant/schema` del CMS)."""
        ...

    async def options(self, *, token: str) -> CreationOptions:
        """Sitios, plantillas y categorías donde el editor puede crear páginas."""
        ...

    async def create_draft(self, new: NewPage, *, token: str) -> Page: ...

    async def copy_to_site(self, page_id: int, site: int, *, token: str) -> int:
        """Copia la página a otro sitio como borrador enlazado; devuelve el id de la copia."""
        ...

    async def save_draft(self, page_id: int, changes: dict[str, Any], *, token: str) -> Page:
        """Guarda `changes` como borrador: la versión publicada no cambia."""
        ...
