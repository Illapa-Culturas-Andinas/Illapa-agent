from langchain_core.tools import BaseTool, tool

from illapa_agent.modules.catalog.domain.models import CatalogItem, CatalogKind
from illapa_agent.modules.catalog.domain.ports import CatalogRepository


def _render(items: list[CatalogItem]) -> str:
    if not items:
        return "Sin resultados publicados."
    return "\n".join(f"- [{i.kind}] {i.title} ({i.slug or i.id}): {i.summary}" for i in items)


def build_tools(repo: CatalogRepository, site: str | None = None) -> list[BaseTool]:
    @tool
    def search_catalog(kind: CatalogKind, query: str) -> str:
        """Busca tours, destinations o experiences publicados por texto en el título."""
        return _render(repo.search(kind, query, site=site))

    return [search_catalog]
