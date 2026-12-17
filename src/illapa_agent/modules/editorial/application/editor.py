from illapa_agent.modules.editorial.domain.models import (
    Page,
    PageSummary,
    TextEdit,
    TextField,
)
from illapa_agent.modules.editorial.domain.ports import PagesRepository
from illapa_agent.modules.editorial.domain.texts import apply_edits, extract_texts


class PageEditor:
    """Casos de uso: buscar páginas, leer sus textos y guardar textos corregidos como borrador."""

    def __init__(self, repo: PagesRepository) -> None:
        self._repo = repo

    async def search(self, query: str, *, token: str) -> list[PageSummary]:
        return await self._repo.search(query.strip(), token=token)

    async def read_texts(self, page_id: int, *, token: str) -> tuple[Page, list[TextField]]:
        page = await self._repo.get(page_id, token=token)
        return page, extract_texts(page.document)

    async def update_texts(self, page_id: int, edits: list[TextEdit], *, token: str) -> Page:
        """Aplica las ediciones sobre la versión actual y la guarda como borrador.

        Se relee la página justo antes de escribir: si alguien cambió un texto desde que el
        agente lo leyó, la edición se rechaza en vez de pisar ese cambio.
        """
        page = await self._repo.get(page_id, token=token)
        updated, touched = apply_edits(page.document, edits)
        changes = {key: updated[key] for key in sorted(touched)}
        return await self._repo.save_draft(page_id, changes, token=token)
