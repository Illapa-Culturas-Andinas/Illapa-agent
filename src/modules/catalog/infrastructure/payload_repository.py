from typing import Any

import httpx

from illapa_agent.modules.catalog.domain.models import CatalogItem, CatalogKind
from illapa_agent.shared.config import Settings


class PayloadCatalogRepository:
    """Adaptador REST de solo lectura sobre Payload CMS (`/api/<colección>`)."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        headers = {}
        if settings.cms_api_key:
            headers["Authorization"] = f"users API-Key {settings.cms_api_key.get_secret_value()}"
        self._client = client or httpx.Client(
            base_url=settings.cms_base_url, headers=headers, timeout=settings.cms_timeout_seconds
        )

    def search(
        self, kind: CatalogKind, query: str, *, site: str | None = None, limit: int = 5
    ) -> list[CatalogItem]:
        params: dict[str, Any] = {
            "where[title][like]": query,
            "where[_status][equals]": "published",
            "limit": limit,
            "depth": 0,
        }
        if site:
            params["where[site][equals]"] = site
        response = self._client.get(f"/api/{kind}", params=params)
        response.raise_for_status()
        return [
            CatalogItem(
                id=str(doc["id"]),
                kind=kind,
                title=doc.get("title", ""),
                summary=doc.get("summary", ""),
                slug=doc.get("slug"),
            )
            for doc in response.json().get("docs", [])
        ]
