"""API HTTP del chat del CMS contra un PostgreSQL real (`ILLAPA_TEST_DATABASE_URL`).

El modelo y el CMS se sustituyen: un módulo de prueba responde con la sesión que recibió y
la validación de sesión es un diccionario token -> id de usuario.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from illapa_agent.entrypoints.http import Services, build_api, cms_editor_resolver
from illapa_agent.modules.editorial import DRAFT_SAVED_PREFIX, SuggestionRequest
from illapa_agent.orchestrator import build_orchestrator
from illapa_agent.persistence import Persistence
from illapa_agent.shared.config import Settings
from illapa_agent.shared.context import AgentContext
from illapa_agent.shared.module import ModuleContext
from illapa_agent.shared.state import AgentState
from tests.conftest import StubLLM
from tests.integration.conftest import ADMIN_URL

pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="ILLAPA_TEST_DATABASE_URL no definida")

ANA, LUIS = "token-ana", "token-luis"
EDITORS = {ANA: 2, LUIS: 3}


class ContextModule:
    """Responde con lo que recibió: la sesión del editor y el mensaje que vio el modelo."""

    name, description = "editorial", "módulo de prueba"

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.release.set()

    def build_graph(self, _ctx: ModuleContext) -> CompiledStateGraph[Any, Any, Any, Any]:
        release = self.release

        async def answer(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
            await release.wait()
            seen = state["messages"][-1].content
            messages: list[Any] = []
            if "guarda" in str(seen):
                messages.append(ToolMessage(f"{DRAFT_SAVED_PREFIX}: 1 texto(s)", tool_call_id="1"))
            ctx = runtime.context
            messages.append(AIMessage(f"user={ctx.user_id} token={ctx.cms_token} vio={seen!r}"))
            return {"messages": messages}

        graph = StateGraph(AgentState, context_schema=AgentContext)
        graph.add_node("answer", answer)
        graph.add_edge(START, "answer")
        graph.add_edge("answer", END)
        return graph.compile(name=self.name)


async def resolve(token: str) -> int | None:
    return EDITORS.get(token)


async def propose(request: SuggestionRequest) -> str:
    return f"{request.mode}:{request.language}:{request.max_length}:{request.context}"


@pytest.fixture
def module() -> ContextModule:
    return ContextModule()


@pytest.fixture
async def client(
    persistence: Persistence, settings: Settings, module: ContextModule
) -> AsyncIterator[httpx.AsyncClient]:
    ctx = ModuleContext(settings=settings, llm=cast(Any, StubLLM("editorial")))
    graph = build_orchestrator(ctx, [module], checkpointer=persistence.checkpointer)
    api = build_api(Services(persistence, graph, resolve, propose, cast(Any, None)))
    transport = httpx.ASGITransport(app=api)
    async with httpx.AsyncClient(transport=transport, base_url="http://agent") as http:
        yield http


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"JWT {token}"}


async def test_sin_sesion_valida_responde_401(client: httpx.AsyncClient) -> None:
    assert (await client.get("/v1/health")).json() == {"status": "ok"}
    assert (await client.get("/v1/conversations")).status_code == 401
    assert (await client.get("/v1/conversations", headers=auth("vencido"))).status_code == 401
    bad = {"Authorization": "Basic abc"}
    assert (await client.post("/v1/conversations", headers=bad)).status_code == 401


async def test_conversacion_completa_con_la_sesion_del_editor(client: httpx.AsyncClient) -> None:
    created = await client.post("/v1/conversations", headers=auth(ANA))
    assert created.status_code == 201
    thread = created.json()["id"]

    reply = await client.post(
        f"/v1/conversations/{thread}/messages",
        headers=auth(ANA),
        json={"text": "  Corrige la ortografía  ", "pageId": 9},
    )
    assert reply.status_code == 200
    body = reply.json()
    assert body["id"] == thread and body["saved"] is False
    user, assistant = body["messages"]
    # El editor ve su mensaje; el modelo además sabe qué página tiene abierta.
    assert user == {"role": "user", "text": "Corrige la ortografía"}
    assert assistant["role"] == "assistant"
    assert assistant["text"].startswith(f"user=2 token={ANA} vio=")
    assert "la página con id 9" in assistant["text"]

    second = await client.post(
        f"/v1/conversations/{thread}/messages", headers=auth(ANA), json={"text": "Sí, guarda"}
    )
    assert second.json()["saved"] is True
    assert len(second.json()["messages"]) == 4  # sin mensajes de herramientas

    history = await client.get(f"/v1/conversations/{thread}/messages", headers=auth(ANA))
    assert history.json()["messages"] == second.json()["messages"]
    assert history.json()["saved"] is False

    listed = (await client.get("/v1/conversations", headers=auth(ANA))).json()["conversations"]
    assert [(c["id"], c["preview"]) for c in listed] == [(thread, "Corrige la ortografía")]


async def test_cada_editor_solo_ve_sus_conversaciones(client: httpx.AsyncClient) -> None:
    thread = (await client.post("/v1/conversations", headers=auth(ANA))).json()["id"]

    assert (await client.get("/v1/conversations", headers=auth(LUIS))).json() == {
        "conversations": []
    }
    url = f"/v1/conversations/{thread}/messages"
    assert (await client.get(url, headers=auth(LUIS))).status_code == 404
    sent = await client.post(url, headers=auth(LUIS), json={"text": "hola"})
    assert sent.status_code == 404
    missing = "/v1/conversations/00000000-0000-0000-0000-000000000000/messages"
    assert (await client.get(missing, headers=auth(ANA))).status_code == 404
    assert (
        await client.get("/v1/conversations/no-uuid/messages", headers=auth(ANA))
    ).status_code == 422


@pytest.mark.parametrize(
    "payload",
    [{"text": ""}, {"text": "x" * 8001}, {"text": "hola", "pageId": 0}, {}],
)
async def test_valida_el_mensaje(client: httpx.AsyncClient, payload: dict[str, Any]) -> None:
    thread = (await client.post("/v1/conversations", headers=auth(ANA))).json()["id"]
    sent = await client.post(
        f"/v1/conversations/{thread}/messages", headers=auth(ANA), json=payload
    )
    assert sent.status_code == 422


async def test_un_mensaje_a_la_vez_por_conversacion(
    client: httpx.AsyncClient, module: ContextModule
) -> None:
    thread = (await client.post("/v1/conversations", headers=auth(ANA))).json()["id"]
    url = f"/v1/conversations/{thread}/messages"
    module.release.clear()

    first = asyncio.create_task(client.post(url, headers=auth(ANA), json={"text": "uno"}))
    for _ in range(100):
        await asyncio.sleep(0.02)
        busy = await client.post(url, headers=auth(ANA), json={"text": "dos"})
        if busy.status_code == 409:
            break
    assert busy.status_code == 409
    module.release.set()
    assert (await first).status_code == 200

    again = await client.post(url, headers=auth(ANA), json={"text": "tres"})
    assert again.status_code == 200
    assert [m["text"] for m in again.json()["messages"] if m["role"] == "user"] == ["uno", "tres"]


async def test_resolver_de_sesion_consulta_al_cms(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/users/me"
        token = request.headers["Authorization"].removeprefix("JWT ")
        user = {"id": EDITORS[token]} if token in EDITORS else None
        return httpx.Response(200, content=json.dumps({"user": user}))

    http = httpx.AsyncClient(base_url="http://cms", transport=httpx.MockTransport(handler))
    resolve_editor = cms_editor_resolver(settings, client=http)
    assert await resolve_editor(ANA) == 2
    assert await resolve_editor("otro") is None
