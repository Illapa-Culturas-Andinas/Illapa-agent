import time
from typing import Any

import httpx

from illapa_agent.modules.editorial.domain.models import (
    Category,
    CmsUnauthorized,
    CreationOptions,
    EditRejected,
    NewPage,
    Page,
    PageNotFound,
    PageResults,
    PageSearch,
    PageSummary,
    Site,
    Template,
)
from illapa_agent.shared.config import Settings


def _summary(doc: dict[str, Any]) -> PageSummary:
    site = doc.get("site")
    return PageSummary(
        id=int(doc["id"]),
        title=str(doc.get("title") or ""),
        path=doc.get("path"),
        status=doc.get("_status"),
        site=site.get("id") if isinstance(site, dict) else site,
    )


def _errors(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300]
    messages = [str(e.get("message", "")) for e in body.get("errors", []) if isinstance(e, dict)]
    for error in body.get("errors", []):
        for field in (error.get("data") or {}).get("errors", []) if isinstance(error, dict) else []:
            messages.append(f"{field.get('path')}: {field.get('message')}")
    return "; ".join(m for m in messages if m) or response.reason_phrase


class PayloadPagesRepository:
    """Colección `pages` de Payload por su API REST, con la sesión del editor.

    El CMS aplica sus permisos: un editor solo ve y edita las páginas de sus sitios. Se lee
    y se escribe con `depth=0` (relaciones como ids) para devolver el documento tal cual.
    """

    # El esquema solo cambia con un despliegue del CMS: se reutiliza unos minutos.
    SCHEMA_TTL_SECONDS = 300.0

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(
            base_url=settings.cms_base_url, timeout=settings.cms_timeout_seconds
        )
        self._schema: tuple[float, dict[str, Any]] | None = None

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"JWT {token}"}

    async def _check(self, response: httpx.Response, token: str) -> None:
        if response.status_code == 401:
            raise CmsUnauthorized(_errors(response))
        if response.status_code == 403 and not await self._session_valid(token):
            # Payload responde 403 tanto a una sesión vencida como a una página ajena.
            raise CmsUnauthorized(_errors(response))
        if response.status_code in (403, 404):
            raise PageNotFound(_errors(response))
        if response.status_code in (400, 409):
            raise EditRejected(f"El CMS rechazó el cambio: {_errors(response)}")
        response.raise_for_status()

    async def _session_valid(self, token: str) -> bool:
        response = await self._client.get("/api/users/me", headers=self._auth(token))
        return response.is_success and bool(response.json().get("user"))

    async def search(self, search: PageSearch, *, token: str, limit: int = 20) -> PageResults:
        params: dict[str, Any] = {
            "draft": "true",
            "depth": 0,
            "limit": limit,
            "sort": "-updatedAt",
            "select[title]": "true",
            "select[path]": "true",
            "select[site]": "true",
            "select[_status]": "true",
        }
        if search.title:
            params["where[title][like]"] = search.title
        if search.site is not None:
            params["where[site][equals]"] = search.site
        if search.template is not None:
            params["where[template][equals]"] = search.template
        response = await self._client.get("/api/pages", params=params, headers=self._auth(token))
        await self._check(response, token)
        body = response.json()
        pages = [_summary(doc) for doc in body.get("docs", [])]
        return PageResults(total=int(body.get("totalDocs", len(pages))), pages=pages)

    async def get(self, page_id: int, *, token: str) -> Page:
        response = await self._client.get(
            f"/api/pages/{int(page_id)}",
            params={"draft": "true", "depth": 0},
            headers=self._auth(token),
        )
        await self._check(response, token)
        doc = response.json()
        return Page(summary=_summary(doc), document=doc, updated_at=doc.get("updatedAt"))

    async def get_schema(self, *, token: str) -> dict[str, Any]:
        if self._schema and time.monotonic() - self._schema[0] < self.SCHEMA_TTL_SECONDS:
            return self._schema[1]
        response = await self._client.get("/api/assistant/schema", headers=self._auth(token))
        if response.status_code == 401:
            raise CmsUnauthorized(_errors(response))
        response.raise_for_status()
        schema: dict[str, Any] = response.json()
        self._schema = (time.monotonic(), schema)
        return schema

    async def options(self, *, token: str) -> CreationOptions:
        response = await self._client.get("/api/assistant/options", headers=self._auth(token))
        await self._check(response, token)
        data = response.json()
        return CreationOptions(
            sites=[Site(s["id"], str(s["name"]), str(s["locale"])) for s in data["sites"]],
            templates=[Template(t["id"], str(t["name"])) for t in data["templates"]],
            categories=[
                Category(c["id"], str(c["title"]), str(c.get("path") or ""), c["site"])
                for c in data["categories"]
            ],
        )

    async def create_draft(self, new: NewPage, *, token: str) -> Page:
        body: dict[str, Any] = {"title": new.title, "site": new.site, "_status": "draft"}
        if new.template is not None:
            body["template"] = new.template
        if new.category is not None:
            body["category"] = new.category
        response = await self._client.post(
            "/api/pages",
            params={"draft": "true", "depth": 0},
            json=body,
            headers=self._auth(token),
        )
        await self._check(response, token)
        doc = response.json().get("doc", {})
        return Page(summary=_summary(doc), document=doc, updated_at=doc.get("updatedAt"))

    async def copy_to_site(self, page_id: int, site: int, *, token: str) -> int:
        response = await self._client.post(
            f"/api/pages/{int(page_id)}/copy", json={"site": site}, headers=self._auth(token)
        )
        await self._check(response, token)
        return int(response.json()["id"])

    async def save_draft(self, page_id: int, changes: dict[str, Any], *, token: str) -> Page:
        response = await self._client.patch(
            f"/api/pages/{int(page_id)}",
            params={"draft": "true", "depth": 0},
            json={**changes, "_status": "draft"},
            headers=self._auth(token),
        )
        await self._check(response, token)
        doc = response.json().get("doc", {})
        return Page(summary=_summary(doc), document=doc, updated_at=doc.get("updatedAt"))
