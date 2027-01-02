"""API HTTP del agente para el chat del CMS: `uv run illapa-agent-serve`.

El panel del CMS no llama aquí directamente: su servidor reenvía cada petición con la sesión
del editor (`Authorization: JWT <token>`). El agente valida esa sesión contra el CMS
(`/api/users/me`) y actúa con ella: cada editor solo ve sus conversaciones y solo edita las
páginas que el CMS le deja editar.
"""

import asyncio
import logging
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field

from illapa_agent.modules.editorial import (
    DRAFT_SAVED_PREFIX,
    SeoProposal,
    SeoRequest,
    SuggestionRequest,
    propose_seo,
    suggest,
)
from illapa_agent.persistence import ConversationNotFound, Persistence
from illapa_agent.shared.config import Settings, get_settings
from illapa_agent.shared.context import AgentContext
from illapa_agent.shared.llm import build_chat_model, build_suggestion_model, failure_code

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Editor:
    id: int
    token: str


ResolveEditor = Callable[[str], Awaitable[int | None]]
Suggest = Callable[[SuggestionRequest], Awaitable[str]]
ProposeSeo = Callable[[SeoRequest], Awaitable[SeoProposal]]


class SendMessage(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    pageId: int | None = Field(default=None, gt=0)


class ContextField(BaseModel):
    label: str = Field(max_length=200)
    text: str = Field(max_length=2000)


class AskSuggestion(BaseModel):
    mode: Literal["complete", "write", "improve"]
    label: str = Field(min_length=1, max_length=200)
    language: Literal["es", "en", "pt"]
    text: str = Field(default="", max_length=8000)
    maxLength: int | None = Field(default=None, gt=0)
    context: list[ContextField] = Field(default_factory=list, max_length=40)


class PageText(BaseModel):
    label: str = Field(max_length=200)
    text: str = Field(max_length=4000)


class AskSeo(BaseModel):
    language: Literal["es", "en", "pt"]
    panelLanguage: Literal["es", "en", "pt"] = "es"
    keyword: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=6000)
    faq: bool = True
    context: list[PageText] = Field(min_length=1, max_length=80)


def _text(message: AnyMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "") if isinstance(part, dict) else str(part) for part in content
    )


def visible_messages(messages: Sequence[AnyMessage]) -> list[dict[str, str]]:
    """Lo que ve el editor: sus mensajes y las respuestas del asistente (sin herramientas)."""
    out: list[dict[str, str]] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            shown = message.additional_kwargs.get("display_text")
            out.append(
                {"role": "user", "text": shown if isinstance(shown, str) else _text(message)}
            )
        elif isinstance(message, AIMessage) and _text(message).strip():
            out.append({"role": "assistant", "text": _text(message)})
    return out


def saved_draft(messages: Sequence[AnyMessage]) -> bool:
    return any(
        isinstance(m, ToolMessage) and _text(m).startswith(DRAFT_SAVED_PREFIX) for m in messages
    )


def human_message(text: str, page_id: int | None) -> HumanMessage:
    if page_id is None:
        return HumanMessage(text)
    # El modelo sabe qué página tiene abierta el editor; el editor ve solo su mensaje.
    content = f"[El editor tiene abierta en el CMS la página con id {page_id}.]\n{text}"
    return HumanMessage(content, additional_kwargs={"display_text": text})


def cms_editor_resolver(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> ResolveEditor:
    """Valida la sesión contra el CMS y devuelve el id del usuario (o None si no es válida)."""
    http = client or httpx.AsyncClient(
        base_url=settings.cms_base_url, timeout=settings.cms_timeout_seconds
    )

    async def resolve(token: str) -> int | None:
        try:
            response = await http.get("/api/users/me", headers={"Authorization": f"JWT {token}"})
        except httpx.HTTPError as error:
            raise HTTPException(503, "cms_unreachable") from error
        if not response.is_success:
            return None
        user = response.json().get("user")
        return (
            user.get("id") if isinstance(user, dict) and isinstance(user.get("id"), int) else None
        )

    return resolve


@dataclass
class Services:
    persistence: Persistence
    graph: Any
    resolve_editor: ResolveEditor
    suggest: Suggest
    propose_seo: ProposeSeo


def suggester(settings: Settings) -> Suggest:
    llm = build_suggestion_model(settings)

    async def ask(request: SuggestionRequest) -> str:
        async with asyncio.timeout(settings.suggestion_timeout_seconds):
            return await suggest(llm, request)

    return ask


def seo_proposer(settings: Settings) -> ProposeSeo:
    """Con el modelo del chat: es lo que se lee en Google, y se pide una vez por página."""
    llm = build_chat_model(settings)

    async def ask(request: SeoRequest) -> SeoProposal:
        async with asyncio.timeout(settings.seo_timeout_seconds):
            return await propose_seo(llm, request)

    return ask


def build_api(
    services: Services | None = None,
    lifespan: Callable[[FastAPI], Any] | None = None,
) -> FastAPI:
    """Rutas de la API. Con `services` (pruebas) quedan listas; sin ellos, `lifespan` debe
    guardarlos en `app.state.services` al arrancar."""
    api = FastAPI(title="Illapa Agent", docs_url=None, redoc_url=None, lifespan=lifespan)
    if services is not None:
        api.state.services = services
    locks: dict[str, asyncio.Lock] = {}

    def deps() -> Services:
        found: Services | None = getattr(api.state, "services", None)
        if found is None:
            raise HTTPException(503, "starting")
        return found

    async def editor(request: Request) -> Editor:
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme not in ("JWT", "Bearer") or not token:
            raise HTTPException(401, "unauthorized")
        user_id = await deps().resolve_editor(token)
        if user_id is None:
            raise HTTPException(401, "unauthorized")
        return Editor(id=user_id, token=token)

    CurrentEditor = Annotated[Editor, Depends(editor)]

    async def config_for(thread_id: str, who: Editor) -> Any:
        try:
            return await deps().persistence.config_for(thread_id, who.id)
        except ConversationNotFound as error:
            raise HTTPException(404, "not_found") from error

    async def history(thread_id: str, config: Any, *, saved: bool = False) -> dict[str, Any]:
        state = await deps().graph.aget_state(config)
        messages = state.values.get("messages", []) if state.values else []
        return {"id": thread_id, "messages": visible_messages(messages), "saved": saved}

    @api.get("/v1/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/v1/conversations")
    async def conversations(who: CurrentEditor) -> dict[str, Any]:
        persistence, graph = deps().persistence, deps().graph
        threads = await persistence.threads.list_for_user(who.id, limit=30)
        items = []
        for thread in threads:
            state = await graph.aget_state({"configurable": {"thread_id": str(thread.thread_id)}})
            shown = visible_messages(state.values.get("messages", []) if state.values else [])
            first = next((m["text"] for m in shown if m["role"] == "user"), None)
            items.append(
                {
                    "id": str(thread.thread_id),
                    "createdAt": thread.created_at.isoformat(),
                    "preview": first[:120] if first else None,
                }
            )
        return {"conversations": items}

    @api.post("/v1/conversations", status_code=201)
    async def create(who: CurrentEditor) -> dict[str, str]:
        thread = await deps().persistence.start_conversation(who.id)
        return {"id": str(thread.thread_id), "createdAt": thread.created_at.isoformat()}

    @api.get("/v1/conversations/{thread_id}/messages")
    async def messages(thread_id: UUID, who: CurrentEditor) -> dict[str, Any]:
        config = await config_for(str(thread_id), who)
        return await history(str(thread_id), config)

    @api.post("/v1/conversations/{thread_id}/messages")
    async def send(thread_id: UUID, body: SendMessage, who: CurrentEditor) -> dict[str, Any]:
        key = str(thread_id)
        graph = deps().graph
        config = await config_for(key, who)
        lock = locks.setdefault(key, asyncio.Lock())
        if lock.locked():
            raise HTTPException(409, "busy")
        async with lock:
            before = await graph.aget_state(config)
            count = len(before.values.get("messages", [])) if before.values else 0
            try:
                result = await graph.ainvoke(
                    {"messages": [human_message(body.text.strip(), body.pageId)]},
                    config,
                    context=AgentContext(cms_token=who.token, user_id=who.id),
                )
            except Exception as error:  # el modelo o un servicio externo falló
                log.exception("El agente falló en la conversación %s", key)
                raise HTTPException(502, failure_code(error)) from error
            finally:
                locks.pop(key, None)
        return await history(key, config, saved=saved_draft(result["messages"][count:]))

    @api.post("/v1/suggestions")
    async def suggestions(body: AskSuggestion, _who: CurrentEditor) -> dict[str, str]:
        request = SuggestionRequest(
            mode=body.mode,
            label=body.label,
            language=body.language,
            text=body.text,
            max_length=body.maxLength,
            context=[(item.label, item.text) for item in body.context],
        )
        try:
            return {"text": await deps().suggest(request)}
        except Exception as error:  # el modelo falló o tardó demasiado
            log.exception("Falló una sugerencia")
            raise HTTPException(502, failure_code(error)) from error

    @api.post("/v1/seo")
    async def seo(body: AskSeo, _who: CurrentEditor) -> SeoProposal:
        request = SeoRequest(
            language=body.language,
            panel_language=body.panelLanguage,
            keyword=body.keyword,
            notes=body.notes,
            faq=body.faq,
            context=[(item.label, item.text) for item in body.context],
        )
        try:
            return await deps().propose_seo(request)
        except Exception as error:  # el modelo falló o tardó demasiado
            log.exception("Falló una propuesta de SEO")
            raise HTTPException(502, failure_code(error)) from error

    return api


def create_app(settings: Settings | None = None) -> FastAPI:
    """Aplicación de producción: abre la base del agente y arma el grafo al arrancar."""
    from illapa_agent.bootstrap import create_app as create_graph
    from illapa_agent.persistence import open_persistence

    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_persistence(settings) as persistence:
            graph = create_graph(checkpointer=persistence.checkpointer, settings=settings)
            app.state.services = Services(
                persistence,
                graph,
                cms_editor_resolver(settings),
                suggester(settings),
                seo_proposer(settings),
            )
            yield

    return build_api(lifespan=lifespan)


def main() -> None:
    import uvicorn

    settings = get_settings()
    if sys.platform == "win32":  # psycopg async no funciona con el bucle Proactor
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    uvicorn.run(create_app(settings), host=settings.http_host, port=settings.http_port)
