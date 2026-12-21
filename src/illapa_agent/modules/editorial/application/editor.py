import asyncio
from collections import defaultdict
from typing import Any

from illapa_agent.modules.editorial.domain.models import Page, PageSummary, PageTexts, TextEdit
from illapa_agent.modules.editorial.domain.ports import PagesRepository
from illapa_agent.modules.editorial.domain.schema import PageSchema
from illapa_agent.modules.editorial.domain.texts import (
    add_component,
    add_rows,
    apply_edits,
    extract,
)


class PageEditor:
    """Casos de uso: buscar páginas, leer sus textos, corregirlos o completarlos y agregar
    filas o componentes. Todo se guarda como borrador.

    Cada escritura relee la página justo antes de guardar: si alguien cambió un texto desde
    que el agente lo leyó, el cambio se rechaza en vez de pisarlo. Las escrituras sobre una
    misma página van de una en una: el modelo puede pedir varias herramientas a la vez y cada
    una guarda la lista completa de componentes, así que en paralelo una borraría a la otra.
    """

    def __init__(self, repo: PagesRepository) -> None:
        self._repo = repo
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def _schema(self, token: str) -> PageSchema:
        return PageSchema.from_json(await self._repo.get_schema(token=token))

    async def search(self, query: str, *, token: str) -> list[PageSummary]:
        return await self._repo.search(query.strip(), token=token)

    async def read_texts(self, page_id: int, *, token: str) -> tuple[Page, PageTexts]:
        schema = await self._schema(token)
        page = await self._repo.get(page_id, token=token)
        return page, extract(page.document, schema)

    async def update_texts(self, page_id: int, edits: list[TextEdit], *, token: str) -> Page:
        schema = await self._schema(token)
        async with self._locks[page_id]:
            page = await self._repo.get(page_id, token=token)
            updated, touched = apply_edits(page.document, schema, edits)
            return await self._save(page_id, updated, touched, token)

    async def add_rows(
        self, page_id: int, list_path: str, rows: list[dict[str, str]], *, token: str
    ) -> Page:
        schema = await self._schema(token)
        async with self._locks[page_id]:
            page = await self._repo.get(page_id, token=token)
            updated, touched = add_rows(page.document, schema, list_path, rows)
            return await self._save(page_id, updated, touched, token)

    async def add_component(
        self, page_id: int, block_type: str, values: dict[str, str], *, token: str
    ) -> Page:
        schema = await self._schema(token)
        async with self._locks[page_id]:
            page = await self._repo.get(page_id, token=token)
            updated, touched = add_component(page.document, schema, block_type, values)
            return await self._save(page_id, updated, touched, token)

    async def _save(
        self, page_id: int, updated: dict[str, Any], touched: set[str], token: str
    ) -> Page:
        changes = {key: updated[key] for key in sorted(touched)}
        return await self._repo.save_draft(page_id, changes, token=token)
