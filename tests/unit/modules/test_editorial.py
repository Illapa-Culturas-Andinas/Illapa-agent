import asyncio
import copy
import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from illapa_agent.modules.editorial import DRAFT_SAVED_PREFIX, EditorialModule
from illapa_agent.modules.editorial.application.editor import PageEditor
from illapa_agent.modules.editorial.domain.models import (
    Category,
    CmsUnauthorized,
    CopyIncomplete,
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
    TextEdit,
    TextField,
)
from illapa_agent.modules.editorial.domain.schema import PageSchema
from illapa_agent.modules.editorial.domain.texts import (
    add_component,
    add_rows,
    apply_edits,
    extract,
)
from illapa_agent.modules.editorial.infrastructure.payload_pages import PayloadPagesRepository
from illapa_agent.orchestrator import build_orchestrator
from illapa_agent.shared.config import Settings
from illapa_agent.shared.context import AgentContext
from illapa_agent.shared.module import ModuleContext

FIXTURES = Path(__file__).parents[2] / "fixtures"
SCHEMA_JSON = json.loads((FIXTURES / "cms_schema.json").read_text())
SCHEMA = PageSchema.from_json(SCHEMA_JSON)
FAQ = "components.9.items"
DAYS = "components.4.days"


def page_document() -> dict[str, Any]:
    """Borrador real de la página del Salkantay (Payload, depth=0), con plantilla."""
    return cast(dict[str, Any], json.loads((FIXTURES / "page_salkantay.json").read_text()))


def without_template() -> dict[str, Any]:
    doc = page_document()
    doc["template"] = None
    return doc


def texts_of(doc: dict[str, Any]) -> dict[str, TextField]:
    return {t.path: t for t in extract(doc, SCHEMA).texts}


def test_lista_todos_los_textos_de_prosa_tambien_los_vacios() -> None:
    texts = texts_of(page_document())

    # Vacíos de cualquier componente, no solo SEO y resumen.
    answer_day = texts["components.4.days.0.description"]
    assert answer_day.value == "" and answer_day.label == (
        "Componente 5 (Itinerario) > Días 1 > Descripción (vacío)"
    )
    assert texts["components.6.rows.0.note"].value == ""
    assert texts[f"{FAQ}.0.answer"].value.startswith("No hace falta experiencia")
    assert texts["seo.title"].max_length == 70
    # Datos que el agente no toca: rutas, slugs, enlaces, cifras, altitudes, ids.
    assert not {"slug", "path", "components.4.days.0.altitude", "components.1.groupSize"} & set(
        texts
    )
    assert not any(p.endswith((".id", ".url", ".slotId")) for p in texts)


def test_un_texto_enriquecido_vacio_se_lista_como_un_solo_campo() -> None:
    doc = without_template()
    doc["components"].append({"blockType": "rich-text", "heading": "Nuevo", "body": None})
    texts = texts_of(doc)
    body = texts["components.12.body"]
    assert body.rich and body.value == "" and body.label.endswith("Contenido (vacío)")

    updated, touched = apply_edits(
        doc, SCHEMA, [TextEdit("components.12.body", "", "Primer párrafo.\n\nSegundo.")]
    )
    assert touched == {"components"}
    root = updated["components"][12]["body"]["root"]
    assert [p["children"][0]["text"] for p in root["children"]] == ["Primer párrafo.", "Segundo."]


def test_llena_campos_vacios_de_componentes_sin_tocar_lo_demas() -> None:
    doc = page_document()
    original = copy.deepcopy(doc)
    path = "components.4.days.0.description"

    updated, touched = apply_edits(doc, SCHEMA, [TextEdit(path, "", "Recojo en Cusco a las 4 am.")])

    assert doc == original
    assert touched == {"components"}
    assert updated["components"][4]["days"][0]["description"] == "Recojo en Cusco a las 4 am."
    assert (
        updated["components"][4]["days"][0]["altitude"]
        == original["components"][4]["days"][0]["altitude"]
    )
    assert updated["seo"] == original["seo"]


def test_listas_a_las_que_se_pueden_agregar_filas() -> None:
    lists = {item.path: item for item in extract(page_document(), SCHEMA).lists}

    faq = lists[FAQ]
    assert (faq.rows, faq.max_rows) == (3, 30)
    assert [(f.name, f.required) for f in faq.fields] == [("question", True), ("answer", True)]
    assert [f.name for f in lists[DAYS].fields] == [
        "title",
        "summary",
        "description",
        "meals",
        "accommodation",
    ]
    # La galería pide imágenes y los precios cifras: no se agregan filas solo con texto.
    assert not any(p.startswith(("components.7", "components.6")) for p in lists)


def test_agrega_una_pregunta_frecuente_y_un_dia_de_itinerario() -> None:
    doc = page_document()
    updated, touched = add_rows(
        doc,
        SCHEMA,
        FAQ,
        [{"question": "¿Hay señal de celular?", "answer": "Solo en algunos tramos del camino."}],
    )
    assert touched == {"components"}
    assert updated["components"][9]["items"][-1] == {
        "question": "¿Hay señal de celular?",
        "answer": "Solo en algunos tramos del camino.",
    }
    assert len(updated["components"][9]["items"]) == 4
    assert updated["components"][9]["items"][:3] == doc["components"][9]["items"]

    updated, _ = add_rows(
        updated, SCHEMA, DAYS, [{"title": "Día 5: Cusco", "summary": "", "meals": "Desayuno"}]
    )
    assert updated["components"][4]["days"][-1] == {"title": "Día 5: Cusco", "meals": "Desayuno"}
    assert updated["components"][9]["items"][-1]["question"] == "¿Hay señal de celular?"


@pytest.mark.parametrize(
    ("list_path", "rows", "reason"),
    [
        (FAQ, [], "No hay filas"),
        (FAQ, [{"question": "¿Y?"}], "falta el campo obligatorio 'answer'"),
        (FAQ, [{"question": "¿Y?", "answer": "Sí", "url": "/x/"}], "campos no permitidos"),
        ("components.7.images", [{"caption": "x"}], "no es una lista"),
        ("slug", [{"text": "x"}], "no es una lista"),
        (FAQ, [{"question": "¿Y?", "answer": "Sí"}] * 28, "admite 30 como máximo"),
    ],
)
def test_rechaza_filas_invalidas(list_path: str, rows: list[dict[str, str]], reason: str) -> None:
    with pytest.raises(EditRejected, match=reason):
        add_rows(page_document(), SCHEMA, list_path, rows)


def test_componentes_nuevos_solo_en_paginas_sin_plantilla() -> None:
    locked = extract(page_document(), SCHEMA)
    assert locked.template_locked and locked.components == []
    with pytest.raises(EditRejected, match="plantilla"):
        add_component(page_document(), SCHEMA, "faq", {"heading": "Dudas"})

    free = extract(without_template(), SCHEMA)
    offered = {c.type for c in free.components}
    assert {"faq", "itinerary", "rich-text", "list", "includes"} <= offered
    # Los que dependen de imágenes, enlaces, cifras o coordenadas no se ofrecen.
    assert not {"hero", "gallery", "image", "video", "map", "tour-facts", "cta"} & offered

    updated, touched = add_component(without_template(), SCHEMA, "faq", {"heading": "Más dudas"})
    assert touched == {"components"}
    assert updated["components"][-1] == {"blockType": "faq", "heading": "Más dudas"}
    # Luego sus filas se agregan como en cualquier lista.
    updated, _ = add_rows(
        updated,
        SCHEMA,
        "components.12.items",
        [{"question": "¿Y la propina?", "answer": "Es voluntaria."}],
    )
    assert updated["components"][12]["items"] == [
        {"question": "¿Y la propina?", "answer": "Es voluntaria."}
    ]
    with pytest.raises(EditRejected, match="solo con texto"):
        add_component(without_template(), SCHEMA, "gallery", {"heading": "Fotos"})
    with pytest.raises(EditRejected, match="no hay ningún texto"):
        add_component(without_template(), SCHEMA, "faq", {})


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (TextEdit("slug", "salkantay", "otro"), "no es un texto editable"),
        (TextEdit("components.4.days.0.altitude", "x", "y"), "no es un texto editable"),
        (TextEdit("components.99.heading", "x", "y"), "no es un texto editable"),
        (TextEdit("title", "Otro título", "Nuevo"), "cambió desde que se leyó"),
        (TextEdit("components.4.days.0.description", "algo", "Nuevo"), "cambió desde que se leyó"),
        (
            TextEdit("seo.title", "Trek Salkantay 4 días a Machu Picchu | Illapa", "   "),
            "está vacío",
        ),
        (
            TextEdit("seo.title", "Trek Salkantay 4 días a Machu Picchu | Illapa", "x" * 71),
            "máximo es 70",
        ),
    ],
)
def test_rechaza_ediciones_invalidas(edit: TextEdit, reason: str) -> None:
    with pytest.raises(EditRejected, match=reason):
        apply_edits(page_document(), SCHEMA, [edit])


@pytest.mark.parametrize(
    "seo",
    [None, {}, {"title": None, "description": "", "noindex": True}],
    ids=["seo-nulo", "seo-sin-campos", "seo-vacio"],
)
def test_lista_y_llena_resumen_y_seo_vacios(seo: Any) -> None:
    doc = page_document()
    doc["seo"] = seo
    del doc["excerpt"]

    texts = texts_of(doc)
    for path in ("excerpt", "seo.title", "seo.description"):
        assert texts[path].value == "" and texts[path].label.endswith("(vacío)")

    updated, touched = apply_edits(
        doc,
        SCHEMA,
        [
            TextEdit("seo.title", "", "Trek Salkantay 4 días"),
            TextEdit("excerpt", "", "Cuatro días a pie hasta Machu Picchu."),
        ],
    )
    assert touched == {"seo", "excerpt"}
    assert updated["seo"]["title"] == "Trek Salkantay 4 días"
    assert updated["excerpt"] == "Cuatro días a pie hasta Machu Picchu."
    if seo and "noindex" in seo:
        assert updated["seo"]["noindex"] is True


def test_rechaza_lote_vacio_o_con_rutas_repetidas() -> None:
    with pytest.raises(EditRejected):
        apply_edits(page_document(), SCHEMA, [])
    title = page_document()["title"]
    edit = TextEdit("title", title, "Salkantay")
    with pytest.raises(EditRejected, match="más de un cambio"):
        apply_edits(page_document(), SCHEMA, [edit, edit])


# --- Repositorio REST de Payload -------------------------------------------------------


def _repo(handler: Any, settings: Settings) -> PayloadPagesRepository:
    client = httpx.AsyncClient(base_url="http://cms", transport=httpx.MockTransport(handler))
    return PayloadPagesRepository(settings, client=client)


async def test_repositorio_usa_la_sesion_del_editor_y_guarda_borrador(settings: Settings) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/assistant/schema":
            return httpx.Response(200, json=SCHEMA_JSON)
        if request.method == "GET" and request.url.path == "/api/pages":
            return httpx.Response(200, json={"docs": [page_document()]})
        if request.method == "GET":
            return httpx.Response(200, json=page_document())
        body = json.loads(request.content)
        return httpx.Response(200, json={"doc": {**page_document(), **body}, "message": "ok"})

    repo = _repo(handler, settings)
    results = await repo.search(PageSearch("valle", site=2, template=5), token="tok")
    [found] = results.pages
    page = await repo.get(12, token="tok")
    saved = await repo.save_draft(12, {"title": "Nuevo"}, token="tok")
    schema = await repo.get_schema(token="tok")
    assert await repo.get_schema(token="tok") == schema  # en caché: una sola petición

    doc = page_document()
    assert found == PageSummary(doc["id"], doc["title"], doc["path"], doc["_status"], doc["site"])
    assert page.document["components"][9]["blockType"] == "faq"
    assert schema == SCHEMA_JSON
    assert saved.summary.title == "Nuevo" and saved.summary.status == "draft"
    assert all(c.headers["Authorization"] == "JWT tok" for c in calls)
    search, get, patch, schema_call = calls
    assert schema_call.url.path == "/api/assistant/schema"
    assert search.url.params["where[title][like]"] == "valle"
    assert search.url.params["draft"] == "true"
    assert search.url.params["where[site][equals]"] == "2"
    assert search.url.params["where[template][equals]"] == "5"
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
        (409, True, EditRejected),  # la página ya tiene copia en ese sitio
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
        self.reject_save = False
        self.created: NewPage | None = None
        self.copied: tuple[int, int] | None = None

    async def get_schema(self, *, token: str) -> dict[str, Any]:
        self.tokens.append(token)
        return SCHEMA_JSON

    async def search(self, search: PageSearch, *, token: str, limit: int = 20) -> PageResults:
        self.tokens.append(token)
        doc = self.draft or self.published
        pages = [_page(doc).summary] if search.title.lower() in doc["title"].lower() else []
        return PageResults(total=len(pages), pages=pages)

    async def get(self, page_id: int, *, token: str) -> Page:
        self.tokens.append(token)
        if page_id != 9:
            raise PageNotFound(str(page_id))
        page = _page(copy.deepcopy(self.draft or self.published))
        await asyncio.sleep(0)  # como una respuesta HTTP: otras tareas corren entre medias
        return page

    async def save_draft(self, page_id: int, changes: dict[str, Any], *, token: str) -> Page:
        self.tokens.append(token)
        if self.reject_save:
            raise EditRejected("ruta repetida")
        self.draft = {**(self.draft or self.published), **changes}
        return _page(self.draft)

    async def options(self, *, token: str) -> CreationOptions:
        return CreationOptions(
            sites=[Site(1, "Illapa EN", "en"), Site(2, "Illapa ES", "es")],
            templates=[Template(5, "Tour")],
            categories=[Category(8, "Trekking", "/tours/trekking/", 1)],
        )

    async def create_draft(self, new: NewPage, *, token: str) -> Page:
        self.created = new
        return _page({**page_document(), "id": 77, "title": new.title, "site": new.site})

    async def copy_to_site(self, page_id: int, site: int, *, token: str) -> int:
        self.copied = (page_id, site)
        return 78


def _page(doc: dict[str, Any]) -> Page:
    summary = PageSummary(doc["id"], doc["title"], doc["path"], doc["_status"], doc["site"])
    return Page(summary=summary, document=doc, updated_at=doc["updatedAt"])


async def test_editor_relee_antes_de_guardar_y_no_pisa_cambios_ajenos() -> None:
    pages = FakePages()
    editor = PageEditor(pages)
    _, texts = await editor.read_texts(9, token="t")
    title = next(t for t in texts.texts if t.path == "title")

    pages.published["title"] = "Título cambiado por otra persona"
    with pytest.raises(EditRejected, match="cambió"):
        await editor.update_texts(9, [TextEdit("title", title.value, "Nuevo")], token="t")
    assert pages.draft is None


async def test_crea_paginas_solo_en_sitios_plantillas_y_categorias_del_editor() -> None:
    pages = FakePages()
    editor = PageEditor(pages)
    page = await editor.create(NewPage("Inti Raymi", 1, template=5, category=8), token="t")
    assert page.summary.id == 77 and pages.created == NewPage("Inti Raymi", 1, 5, 8)

    pages.created = None
    for bad, reason in [
        (NewPage("  ", 1), "título"),
        (NewPage("X", 3), "no tiene acceso al sitio 3"),
        (NewPage("X", 1, template=9), "plantilla 9"),
        (NewPage("X", 2, category=8), "no es del sitio 2"),
    ]:
        with pytest.raises(EditRejected, match=reason):
            await editor.create(bad, token="t")
    assert pages.created is None


async def test_la_copia_a_otro_sitio_deriva_su_direccion_del_titulo_traducido() -> None:
    pages = FakePages()
    editor = PageEditor(pages)
    await editor.copy_to_site(9, 1, " Salkantay Trek ", 8, token="t")
    assert pages.copied == (9, 1)
    assert pages.draft is not None
    assert (pages.draft["title"], pages.draft["slug"], pages.draft["category"]) == (
        "Salkantay Trek",
        "",
        8,
    )

    pages.copied = None
    with pytest.raises(EditRejected, match="sitio 3"):
        await editor.copy_to_site(9, 3, "Salkantay Trek", None, token="t")
    assert pages.copied is None

    # La copia ya existe aunque no se le pueda poner su título: se dice, no se oculta.
    pages.reject_save = True
    with pytest.raises(CopyIncomplete, match="id 78"):
        await editor.copy_to_site(9, 1, "Salkantay Trek", None, token="t")


async def test_repositorio_crea_y_copia_paginas(settings: Settings) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/assistant/options":
            return httpx.Response(
                200,
                json={
                    "sites": [{"id": 1, "name": "EN", "locale": "en"}],
                    "templates": [{"id": 5, "name": "Tour"}],
                    "categories": [{"id": 8, "title": "Trekking", "path": None, "site": 1}],
                },
            )
        if request.url.path.endswith("/copy"):
            return httpx.Response(200, json={"id": 78})
        return httpx.Response(201, json={"doc": {**page_document(), "id": 77}})

    repo = _repo(handler, settings)
    options = await repo.options(token="tok")
    page = await repo.create_draft(NewPage("Inti Raymi", 1, 5, 8), token="tok")
    assert await repo.copy_to_site(9, 1, token="tok") == 78
    assert options.categories == [Category(8, "Trekking", "", 1)] and page.summary.id == 77
    _, create, copied = calls
    assert create.url.path == "/api/pages" and create.url.params["draft"] == "true"
    assert json.loads(create.content) == {
        "title": "Inti Raymi",
        "site": 1,
        "_status": "draft",
        "template": 5,
        "category": 8,
    }
    assert copied.url.path == "/api/pages/9/copy" and json.loads(copied.content) == {"site": 1}
    assert all(c.headers["Authorization"] == "JWT tok" for c in calls)


async def test_escrituras_simultaneas_en_la_misma_pagina_no_se_pisan() -> None:
    pages = FakePages()
    editor = PageEditor(pages)
    faq_row = {"question": "¿Puedo alquilar bastones?", "answer": "Sí, en Cusco."}

    await asyncio.gather(
        editor.add_rows(9, FAQ, [faq_row], token="t"),
        editor.add_rows(9, DAYS, [{"title": "Día 5"}], token="t"),
        editor.update_texts(
            9, [TextEdit("components.4.days.0.description", "", "Recojo a las 4 am.")], token="t"
        ),
    )

    assert pages.draft is not None
    components = pages.draft["components"]
    assert components[9]["items"][-1] == faq_row
    assert components[4]["days"][-1] == {"title": "Día 5"}
    assert components[4]["days"][0]["description"] == "Recojo a las 4 am."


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


def _call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


async def test_flujo_completo_completa_vacios_y_agrega_filas_con_la_sesion_del_editor(
    settings: Settings,
) -> None:
    pages = FakePages()
    empty = "components.4.days.0.description"
    messages = [
        _call("read_page_texts", {"page_id": 9}, "1"),
        _call(
            "update_page_texts",
            {
                "page_id": 9,
                "changes": [
                    {"path": empty, "current_text": "", "new_text": "Recojo en Cusco a las 4 am."}
                ],
            },
            "2",
        ),
        _call(
            "add_page_items",
            {
                "page_id": 9,
                "list_path": FAQ,
                "rows": [{"question": "¿Hay señal?", "answer": "Solo en algunos tramos."}],
            },
            "3",
        ),
        _call(
            "add_page_items",
            {"page_id": 9, "list_path": DAYS, "rows": [{"title": "Día 5: Cusco"}]},
            "4",
        ),
        _call("add_page_component", {"page_id": 9, "component_type": "faq", "fields": {}}, "5"),
        AIMessage("Listo: guardado como borrador."),
    ]
    app = _app(messages, pages, settings)

    result = await app.ainvoke(
        {"messages": [HumanMessage("Completa la página 9")]},
        context=AgentContext(cms_token="sesion-editor", user_id=7),
    )

    read, update, faq, day, component = [
        m.content for m in result["messages"] if isinstance(m, ToolMessage)
    ]
    assert f"[{empty}]" in read and "Descripción (vacío): ''" in read
    assert (
        f"[{FAQ}]" in read and "tiene 3 fila(s); admite hasta 30, se pueden agregar 27 más" in read
    )
    assert "la página usa una plantilla" in read
    assert update.startswith("Guardado como borrador: 1 texto(s)")
    assert faq.startswith(f"Guardado como borrador: 1 fila(s) nueva(s) en {FAQ}")
    assert day.startswith("Guardado como borrador")
    assert component.startswith("No se guardó ningún cambio") and "plantilla" in component

    assert pages.draft is not None
    draft = pages.draft["components"]
    assert draft[4]["days"][0]["description"] == "Recojo en Cusco a las 4 am."
    assert draft[9]["items"][-1] == {"question": "¿Hay señal?", "answer": "Solo en algunos tramos."}
    assert draft[4]["days"][-1] == {"title": "Día 5: Cusco"}
    assert len(pages.published["components"][9]["items"]) == 3  # lo publicado no cambia
    assert set(pages.tokens) == {"sesion-editor"}
    assert result["messages"][-1].content == "Listo: guardado como borrador."


async def test_sin_sesion_del_editor_no_lee_ni_escribe(settings: Settings) -> None:
    pages = FakePages()
    messages = [
        _call("read_page_texts", {"page_id": 9}, "1"),
        AIMessage("No tengo acceso."),
    ]
    result = await _app(messages, pages, settings).ainvoke(
        {"messages": [HumanMessage("Corrige la página 9")]}
    )
    [output] = [m.content for m in result["messages"] if isinstance(m, ToolMessage)]
    assert output.startswith("No hay sesión del editor")
    assert pages.tokens == []


class FailingPages(FakePages):
    """El CMS deja de responder después del primer guardado."""

    async def get(self, page_id: int, *, token: str) -> Page:
        if self.draft is not None:
            raise httpx.ReadTimeout("http://cms:3001 no responde")
        return await super().get(page_id, token=token)


async def test_si_el_cms_falla_a_mitad_se_conserva_lo_guardado(settings: Settings) -> None:
    pages = FailingPages()
    change = {"path": "components.4.days.0.description", "current_text": "", "new_text": "Recojo."}
    messages = [
        _call("update_page_texts", {"page_id": 9, "changes": [change]}, "1"),
        _call("read_page_texts", {"page_id": 9}, "2"),
        AIMessage("Guardé la descripción, pero el CMS dejó de responder."),
    ]

    result = await _app(messages, pages, settings).ainvoke(
        {"messages": [HumanMessage("Apruebo el cambio")]},
        context=AgentContext(cms_token="sesion-editor", user_id=7),
    )

    saved, failed = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert str(saved.content).startswith(DRAFT_SAVED_PREFIX)
    assert failed.status == "error" and "no se sabe si quedó guardado" in failed.content
    assert "http://cms" not in failed.content  # el detalle interno no llega al modelo
    assert result["messages"][-1].content == messages[-1].content
