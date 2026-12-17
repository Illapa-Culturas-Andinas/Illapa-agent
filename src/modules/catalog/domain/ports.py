from typing import Protocol

from illapa_agent.modules.catalog.domain.models import CatalogItem, CatalogKind


class CatalogRepository(Protocol):
    def search(
        self, kind: CatalogKind, query: str, *, site: str | None = None, limit: int = 5
    ) -> list[CatalogItem]: ...
