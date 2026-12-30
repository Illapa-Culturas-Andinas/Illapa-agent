import asyncio
from collections import defaultdict
from typing import Any

from illapa_agent.modules.editorial.domain.models import (
    CopyIncomplete,
    CreationOptions,
    EditRejected,
    NewPage,
    Page,
    PageResults,
    PageSearch,
    PageTexts,
    TextEdit,
)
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

    async def search(self, search: PageSearch, *, token: str) -> PageResults:
        return await self._repo.search(search, token=token)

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

    async def options(self, *, token: str) -> CreationOptions:
        return await self._repo.options(token=token)

    async def create(self, new: NewPage, *, token: str) -> Page:
        self._check_target(await self._repo.options(token=token), new)
        return await self._repo.create_draft(new, token=token)

    async def copy_to_site(
        self, page_id: int, site: int, title: str, category: int | None, *, token: str
    ) -> Page:
        """Copia una página a otro sitio, con el título ya en su idioma. Su dirección se deriva
        del título nuevo: la de la original está en otro idioma."""
        options = await self._repo.options(token=token)
        self._check_target(options, NewPage(title=title, site=site, category=category))
        copy_id = await self._repo.copy_to_site(page_id, site, token=token)
        changes: dict[str, Any] = {"title": title.strip(), "slug": ""}
        if category is not None:
            changes["category"] = category
        async with self._locks[copy_id]:
            try:
                return await self._repo.save_draft(copy_id, changes, token=token)
            except EditRejected as error:
                raise CopyIncomplete(
                    f"la copia se creó con id {copy_id}, pero conserva el título y la dirección "
                    f"de la original: {error}"
                ) from error

    @staticmethod
    def _check_target(options: CreationOptions, new: NewPage) -> None:
        if not new.title.strip():
            raise EditRejected("la página necesita un título")
        if new.site not in {s.id for s in options.sites}:
            raise EditRejected(f"el editor no tiene acceso al sitio {new.site}")
        if new.template is not None and new.template not in {t.id for t in options.templates}:
            raise EditRejected(f"no existe la plantilla {new.template}")
        if new.category is not None and new.category not in {
            c.id for c in options.categories if c.site == new.site
        }:
            raise EditRejected(f"la categoría {new.category} no es del sitio {new.site}")

    async def _save(
        self, page_id: int, updated: dict[str, Any], touched: set[str], token: str
    ) -> Page:
        changes = {key: updated[key] for key in sorted(touched)}
        return await self._repo.save_draft(page_id, changes, token=token)
