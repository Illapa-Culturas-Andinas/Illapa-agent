import httpx

from illapa_agent.modules.catalog.application.tools import build_tools
from illapa_agent.modules.catalog.infrastructure.payload_repository import (
    PayloadCatalogRepository,
)


def test_payload_repository_queries_published_docs(settings) -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["status"] = request.url.params["where[_status][equals]"]
        docs = [{"id": 1, "title": "Camino Inca", "summary": "4 días", "slug": "camino-inca"}]
        return httpx.Response(200, json={"docs": docs})

    client = httpx.Client(base_url="http://cms", transport=httpx.MockTransport(handler))
    repo = PayloadCatalogRepository(settings, client=client)

    [item] = repo.search("tours", "inca")
    assert seen == {"path": "/api/tours", "status": "published"}
    assert item.title == "Camino Inca" and item.kind == "tours"

    [tool] = build_tools(repo)
    assert "Camino Inca" in tool.invoke({"kind": "tours", "query": "inca"})
