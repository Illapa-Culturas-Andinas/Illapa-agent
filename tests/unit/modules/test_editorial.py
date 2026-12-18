import copy
import json
from typing import Any, cast

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from illapa_agent.modules.editorial import EditorialModule
from illapa_agent.modules.editorial.application.editor import PageEditor
from illapa_agent.modules.editorial.domain.models import (
    CmsUnauthorized,
    EditRejected,
    Page,
    PageNotFound,
    PageSummary,
    TextEdit,
)
from illapa_agent.modules.editorial.domain.texts import apply_edits, extract_texts
from illapa_agent.modules.editorial.infrastructure.payload_pages import PayloadPagesRepository
from illapa_agent.orchestrator import build_orchestrator
from illapa_agent.shared.config import Settings
from illapa_agent.shared.context import AgentContext
from illapa_agent.shared.module import ModuleContext


def _lexical_text(text: str, fmt: int = 0) -> dict[str, Any]:
    return {"type": "text", "text": text, "format": fmt, "detail": 0, "mode": "normal",
            "style": "", "version": 1}  # fmt: skip


def page_document() -> dict[str, Any]:
    """Página como la devuelve Payload con depth=0 (estructura de apps/cms)."""
    return {
        "id": 12,
        "title": "Tour al Valle Sagrado",
        "slug": "valle-sagrado",
        "path": "/tours/valle-sagrado/",
        "site": 2,
        "template": 3,
        "_status": "published",
        "updatedAt": "2026-12-17T10:00:00.000Z",
        "excerpt": "Un tour de un dia por el valle sagrado de los incas",
        "seo": {"title": "Valle sagrado", "description": "tour valle", "noindex": False},
        "byline": {"author": "Rosa Quispe", "role": "guia oficial", "reviewedAt": None},
        "components": [
            {
                "id": "c1",
                "blockType": "hero",
                "slotId": "s1",
                "hidden": False,
                "heading": "Valle sagrado de los incas",
                "text": "Visita pisac, ollantaytambo y chinchero en un dia",
                "image": 44,
                "buttons": [{"id": "b1", "label": "Reserva aqui", "url": "/contacto/"}],
            },
            {
                "id": "c2",
                "blockType": "rich-text",
                "slotId": "s2",
                "kicker": "",
                "heading": "Que vas a vivir",
                "body": {
                    "root": {
                        "type": "root",
                        "version": 1,
                        "children": [
                            {
                                "type": "paragraph",
                                "version": 1,
                                "children": [
                                    _lexical_text("Salimos temprano de Cusco "),
                                    _lexical_text("a las 7 am", 1),
                                    {
                                        "type": "link",
                                        "fields": {"url": "https://example.com", "newTab": True},
                                        "children": [_lexical_text("ver mapa")],
                                    },
                                ],
                            }
                        ],
                    }
                },
            },
            {
                "id": "c3",
                "blockType": "faq",
                "slotId": "s3",
                "heading": "Preguntas frecuentes",
                "items": [
                    {
                        "id": "q1",
                        "question": "¿Incluye almuerso?",
                        "answer": "Si, buffet en Urubamba",
                    }
                ],
            },
            {
                "id": "c4",
                "blockType": "tour-facts",
                "slotId": "s4",
                "groupSize": "12",
                "maxAltitude": "3,400 m",
                "difficulty": "facil",
            },
        ],
    }


def test_extrae_solo_textos_de_prosa_con_rutas_y_limites() -> None:
    texts = {t.path: t for t in extract_texts(page_document())}

    assert set(texts) == {
        "title",
        "excerpt",
        "seo.title",
        "seo.description",
        "byline.role",
        "components.0.heading",
        "components.0.text",
        "components.0.buttons.0.label",
        "components.1.heading",
        "components.1.body.root.children.0.children.0.text",
        "components.1.body.root.children.0.children.1.text",
        "components.1.body.root.children.0.children.2.children.0.text",
        "components.2.heading",
        "components.2.items.0.question",
        "components.2.items.0.answer",
        "components.3.difficulty",
    }
    # Datos que el agente no toca: rutas, slugs, enlaces, nombres, cifras, ids.
    assert not {"slug", "path", "byline.author", "components.3.maxAltitude"} & set(texts)
    assert texts["seo.title"].max_length == 70
    assert texts["seo.description"].max_length == 170
    assert texts["excerpt"].max_length == 300
    assert texts["components.2.items.0.answer"].label == (
        "Componente 3 (faq) > Elemento 1 > Respuesta"
    )
    assert texts["components.1.body.root.children.0.children.1.text"].label == (
        "Componente 2 (rich-text) > Texto enriquecido > Párrafo 1.2"
    )


def test_aplica_ediciones_sobre_una_copia_y_conserva_formato() -> None:
    doc = page_document()
    original = copy.deepcopy(doc)
    rich = "components.1.body.root.children.0.children.0.text"

    updated, touched = apply_edits(
        doc,
        [
            TextEdit("components.2.items.0.question", "¿Incluye almuerso?", "¿Incluye almuerzo?"),
            TextEdit(rich, "Salimos temprano de Cusco ", "Salimos temprano del Cusco "),
            TextEdit("seo.title", "Valle sagrado", "Tour al Valle Sagrado de los Incas"),
        ],
    )

    assert doc == original
    assert touched == {"components", "seo"}
    assert updated["components"][2]["items"][0]["question"] == "¿Incluye almuerzo?"
    node = updated["components"][1]["body"]["root"]["children"][0]["children"]
    assert node[0]["text"] == "Salimos temprano del Cusco "  # espacio final conservado
    assert node[1] == original["components"][1]["body"]["root"]["children"][0]["children"][1]
    assert updated["seo"]["noindex"] is False


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (TextEdit("slug", "valle-sagrado", "otro"), "no es un texto editable"),
        (TextEdit("components.0.buttons.0.url", "/contacto/", "/x/"), "no es un texto editable"),
        (TextEdit("byline.author", "Rosa Quispe", "Rosa"), "no es un texto editable"),
        (TextEdit("components.9.heading", "x", "y"), "no es un texto editable"),
        (TextEdit("title", "Otro título", "Nuevo"), "cambió desde que se leyó"),
        (TextEdit("title", "Tour al Valle Sagrado", "   "), "está vacío"),
        (TextEdit("seo.title", "Valle sagrado", "x" * 71), "máximo es 70"),
    ],
)
def test_rechaza_ediciones_invalidas(edit: TextEdit, reason: str) -> None:
    with pytest.raises(EditRejected, match=reason):
        apply_edits(page_document(), [edit])


@pytest.mark.parametrize(
    "seo",
    [None, {}, {"title": None, "description": "", "noindex": True}],
    ids=["seo-nulo", "seo-sin-campos", "seo-vacio"],
)
def test_lista_y_llena_resumen_y_seo_vacios(seo: Any) -> None:
    doc = page_document()
    doc["seo"] = seo
    del doc["excerpt"]
    doc["components"][1]["kicker"] = ""  # otros campos vacíos siguen sin listarse

    texts = {t.path: t for t in extract_texts(doc)}
    for path in ("excerpt", "seo.title", "seo.description"):
        assert texts[path].value == "" and texts[path].label.endswith("(vacío)")
    assert texts["seo.title"].max_length == 70
    assert "components.1.kicker" not in texts

    updated, touched = apply_edits(
        doc,
        [
            TextEdit("seo.title", "", "Tour al Valle Sagrado en 1 día"),
            TextEdit("seo.description", "", "Pisac, Ollantaytambo y Chinchero en un día."),
            TextEdit("excerpt", "", "Un día por el Valle Sagrado de los Incas."),
        ],
    )
    assert touched == {"seo", "excerpt"}
    assert updated["seo"]["title"] == "Tour al Valle Sagrado en 1 día"
    assert updated["seo"]["description"].startswith("Pisac")
    assert updated["excerpt"] == "Un día por el Valle Sagrado de los Incas."
    if seo and "noindex" in seo:
        assert updated["seo"]["noindex"] is True
    with pytest.raises(EditRejected, match="máximo es 70"):
        apply_edits(doc, [TextEdit("seo.title", "", "x" * 71)])
    with pytest.raises(EditRejected, match="cambió"):
        apply_edits(doc, [TextEdit("seo.title", "Otro", "Nuevo")])


def test_rechaza_lote_vacio_o_con_rutas_repetidas() -> None:
    with pytest.raises(EditRejected):
        apply_edits(page_document(), [])
    edit = TextEdit("title", "Tour al Valle Sagrado", "Tour Valle Sagrado")
    with pytest.raises(EditRejected, match="más de un cambio"):
        apply_edits(page_document(), [edit, edit])


# --- Repositorio REST de Payload -------------------------------------------------------


def _repo(handler: Any, settings: Settings) -> PayloadPagesRepository:
    client = httpx.AsyncClient(base_url="http://cms", transport=httpx.MockTransport(handler))
    return PayloadPagesRepository(settings, client=client)


async def test_repositorio_usa_la_sesion_del_editor_y_guarda_borrador(settings: Settings) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET" and request.url.path == "/api/pages":
            return httpx.Response(200, json={"docs": [page_document()]})
        if request.method == "GET":
            return httpx.Response(200, json=page_document())
        body = json.loads(request.content)
        return httpx.Response(200, json={"doc": {**page_document(), **body}, "message": "ok"})

    repo = _repo(handler, settings)
    [found] = await repo.search("valle", token="tok")
    page = await repo.get(12, token="tok")
    saved = await repo.save_draft(12, {"title": "Nuevo"}, token="tok")

    assert found == PageSummary(
        12, "Tour al Valle Sagrado", "/tours/valle-sagrado/", "published", 2
    )
    assert page.document["components"][2]["blockType"] == "faq"
    assert saved.summary.title == "Nuevo" and saved.summary.status == "draft"
    assert all(c.headers["Authorization"] == "JWT tok" for c in calls)
    search, get, patch = calls
    assert search.url.params["where[title][like]"] == "valle"
    assert search.url.params["draft"] == "true"
    assert get.url.path == "/api/pages/12" and get.url.params["draft"] == "true"
    assert patch.method == "PATCH" and patch.url.params["draft"] == "true"
    assert json.loads(patch.content) == {"title": "Nuevo", "_status": "draft"}


@pytest.mark.parametrize(
    ("status", "session_valid", "error"),
    [
        (401, True, CmsUnauthorized),
        (403, False, CmsUnauthorized),  # sesión vencida: Payload responde 403
        (403, True, PageNotFound),  # página de otro sitio
        (404, True, PageNotFound),
        (400, True, EditRejected),
    ],
)
async def test_repositorio_traduce_errores_del_cms(
    settings: Settings, status: int, session_valid: bool, error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/users/me":
            return httpx.Response(200, json={"user": {"id": 2} if session_valid else None})
        return httpx.Response(status, json={"errors": [{"message": "x"}]})

    repo = _repo(handler, settings)
    with pytest.raises(error):
        await repo.get(1, token="tok")


# --- Caso de uso y herramientas ----------------------------------------------------------


class FakePages:
    """Repositorio en memoria con la misma semántica: borrador aparte de lo publicado."""

    def __init__(self) -> None:
        self.published = page_document()
        self.draft: dict[str, Any] | None = None
        self.tokens: list[str] = []

    async def search(self, query: str, *, token: str, limit: int = 10) -> list[PageSummary]:
        self.tokens.append(token)
        doc = self.draft or self.published
        return [_page(doc).summary] if query.lower() in doc["title"].lower() else []

    async def get(self, page_id: int, *, token: str) -> Page:
        self.tokens.append(token)
        if page_id != 12:
            raise PageNotFound(str(page_id))
        return _page(copy.deepcopy(self.draft or self.published))

    async def save_draft(self, page_id: int, changes: dict[str, Any], *, token: str) -> Page:
        self.tokens.append(token)
        self.draft = {**(self.draft or self.published), **changes}
        return _page(self.draft)


def _page(doc: dict[str, Any]) -> Page:
    summary = PageSummary(doc["id"], doc["title"], doc["path"], doc["_status"], doc["site"])
    return Page(summary=summary, document=doc, updated_at=doc["updatedAt"])


async def test_editor_relee_antes_de_guardar_y_no_pisa_cambios_ajenos() -> None:
    pages = FakePages()
    editor = PageEditor(pages)
    _, texts = await editor.read_texts(12, token="t")
    title = next(t for t in texts if t.path == "title")

    pages.published["title"] = "Título cambiado por otra persona"
    with pytest.raises(EditRejected, match="cambió"):
        await editor.update_texts(12, [TextEdit("title", title.value, "Nuevo")], token="t")
    assert pages.draft is None


class ToolCallingFake(GenericFakeChatModel):
    def bind_tools(self, tools: Any, **_kwargs: Any) -> Any:
        return self


def _app(llm_messages: list[AIMessage], pages: FakePages, settings: Settings) -> Any:
    class Router:
        def with_structured_output(self, *_a: Any, **_k: Any) -> Any:
            from illapa_agent.orchestrator.router import RouteDecision

            class _S:
                def invoke(self, _m: Any) -> RouteDecision:
                    return RouteDecision(route="editorial")

            return _S()

    module = EditorialModule(repo=pages)
    module_llm = ToolCallingFake(messages=iter(llm_messages))
    ctx = ModuleContext(settings=settings, llm=cast(Any, module_llm))
    graph = module.build_graph(ctx)
    router_ctx = ModuleContext(settings=settings, llm=cast(Any, Router()))

    class Prebuilt:
        name, description = module.name, module.description

        def build_graph(self, _ctx: ModuleContext) -> Any:
            return graph

    return build_orchestrator(router_ctx, [Prebuilt()])


async def test_flujo_completo_lee_y_guarda_borrador_con_la_sesion_del_editor(
    settings: Settings,
) -> None:
    pages = FakePages()
    question = "components.2.items.0.question"
    messages = [
        AIMessage("", tool_calls=[{"name": "read_page_texts", "args": {"page_id": 12}, "id": "1"}]),
        AIMessage(
            "",
            tool_calls=[
                {
                    "name": "update_page_texts",
                    "args": {
                        "page_id": 12,
                        "changes": [
                            {
                                "path": question,
                                "current_text": "¿Incluye almuerso?",
                                "new_text": "¿Incluye almuerzo?",
                            }
                        ],
                    },
                    "id": "2",
                }
            ],
        ),
        AIMessage("Listo: guardado como borrador."),
    ]
    app = _app(messages, pages, settings)

    result = await app.ainvoke(
        {"messages": [HumanMessage("Corrige la página 12")]},
        context=AgentContext(cms_token="sesion-editor", user_id=7),
    )

    tool_outputs = [m.content for m in result["messages"] if isinstance(m, ToolMessage)]
    assert f"[{question}]" in tool_outputs[0] and "'¿Incluye almuerso?'" in tool_outputs[0]
    assert tool_outputs[1].startswith("Guardado como borrador: 1 texto(s)")
    assert pages.draft is not None
    assert pages.draft["components"][2]["items"][0]["question"] == "¿Incluye almuerzo?"
    assert pages.published["components"][2]["items"][0]["question"] == "¿Incluye almuerso?"
    assert set(pages.tokens) == {"sesion-editor"}
    assert result["messages"][-1].content == "Listo: guardado como borrador."


async def test_sin_sesion_del_editor_no_lee_ni_escribe(settings: Settings) -> None:
    pages = FakePages()
    messages = [
        AIMessage("", tool_calls=[{"name": "read_page_texts", "args": {"page_id": 12}, "id": "1"}]),
        AIMessage("No tengo acceso."),
    ]
    result = await _app(messages, pages, settings).ainvoke(
        {"messages": [HumanMessage("Corrige la página 12")]}
    )
    [output] = [m.content for m in result["messages"] if isinstance(m, ToolMessage)]
    assert output.startswith("No hay sesión del editor")
    assert pages.tokens == []
