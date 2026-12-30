import logging
from collections.abc import Awaitable, Callable

from langchain.agents.middleware import ToolCallRequest
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from illapa_agent.modules.editorial.application.editor import PageEditor
from illapa_agent.modules.editorial.domain.models import (
    CmsUnauthorized,
    CopyIncomplete,
    EditRejected,
    NewPage,
    Page,
    PageNotFound,
    PageSearch,
    PageTexts,
    TextEdit,
)
from illapa_agent.modules.editorial.domain.schema import SchemaField
from illapa_agent.shared.context import AgentContext

log = logging.getLogger(__name__)

NO_SESSION = (
    "No hay sesión del editor en el CMS: no se puede leer ni editar contenido. "
    "Pide al usuario que abra el asistente desde el panel del CMS."
)
SAVED = "Guardado como borrador"


def tool_failed(error: Exception, request: ToolCallRequest) -> str:
    """Fallo imprevisto de una herramienta (el CMS no responde, da un 500...), como respuesta
    para el modelo. Si la excepción saliera del grafo se perdería todo el turno, también lo que
    otras herramientas ya guardaron. El detalle va al registro, no al modelo.
    """
    name = request.tool_call["name"]
    log.error("Falló la herramienta %s", name, exc_info=error)
    return (
        f"Error: {name} no terminó porque el CMS no respondió bien. Si iba a guardar algo, no se "
        "sabe si quedó guardado: vuelve a leer la página antes de repetirlo. Si falla otra vez, no "
        "insistas; dile al editor qué quedó guardado, qué no y que lo intente más tarde."
    )


class TextChange(BaseModel):
    path: str = Field(description="Ruta del campo tal como la devolvió read_page_texts")
    current_text: str = Field(
        description='Texto actual del campo, copiado exactamente ("" si está vacío)'
    )
    new_text: str = Field(description="Texto corregido, mejorado o redactado")


def _token(runtime: ToolRuntime[AgentContext]) -> str | None:
    context = runtime.context
    return context.cms_token if isinstance(context, AgentContext) else None


def _fields(fields: tuple[SchemaField, ...]) -> str:
    return ", ".join(
        f"{f.name}{'*' if f.required else ''} ({f.label or f.name}"
        + (f", máx. {f.max_length}" if f.max_length else "")
        + (
            ", texto enriquecido: párrafos separados por línea en blanco"
            if f.type == "richText"
            else ""
        )
        + ")"
        for f in fields
    )


def render(page: Page, texts: PageTexts) -> str:
    summary = page.summary
    lines = [
        f"Página {summary.id}: {summary.title} "
        f"({summary.path or 'sin ruta'}, {summary.status or 'sin estado'})",
        "",
        "TEXTOS (ruta, campo, límite y texto actual; '' = vacío, se puede redactar):",
    ]
    lines += [
        f"[{t.path}] {t.label}"
        + (f" (máx. {t.max_length} caracteres)" if t.max_length else "")
        + f": {t.value!r}"
        for t in texts.texts
    ]
    if texts.lists:
        lines += ["", "LISTAS A LAS QUE SE PUEDEN AGREGAR FILAS (add_page_items; * = obligatorio):"]
        lines += [
            f"[{item.path}] {item.label}: tiene {item.rows} fila(s)"
            + (
                f"; admite hasta {item.max_rows}, se pueden agregar "
                f"{max(item.max_rows - item.rows, 0)} más"
                if item.max_rows
                else "; sin límite de filas"
            )
            + f". Campos de una fila: {_fields(item.fields)}"
            for item in texts.lists
        ]
    lines.append("")
    if texts.template_locked:
        lines.append(
            "COMPONENTES: la página usa una plantilla, que fija sus componentes; no se pueden "
            "agregar componentes, solo completar los que ya tiene."
        )
    elif texts.components:
        lines.append("COMPONENTES QUE SE PUEDEN AGREGAR AL FINAL (add_page_component):")
        lines += [f"- {c.type} ({c.label}): {_fields(c.fields)}" for c in texts.components]
    return "\n".join(lines)


def build_tools(editor: PageEditor) -> list[BaseTool]:
    async def guarded(
        runtime: ToolRuntime[AgentContext],
        page_id: int,
        action: Callable[[str], Awaitable[str]],
    ) -> str:
        token = _token(runtime)
        if not token:
            return NO_SESSION
        try:
            return await action(token)
        except CmsUnauthorized:
            return NO_SESSION
        except PageNotFound:
            return f"La página {page_id} no existe o el editor no tiene acceso a ella."
        except EditRejected as error:
            return f"No se guardó ningún cambio: {error}"
        except CopyIncomplete as error:
            return f"{SAVED}, pero incompleto: {error}"

    def saved(page: Page, what: str) -> str:
        return (
            f"{SAVED}: {what} en «{page.summary.title}». La versión publicada no cambió; "
            "el editor debe revisarlo y publicarlo en el CMS."
        )

    def created(page: Page, what: str) -> str:
        summary = page.summary
        return (
            f"{SAVED}: {what}, id {summary.id}, ruta {summary.path or 'sin ruta'}. Enlace para el "
            f"editor: [{summary.title}](/admin/collections/pages/{summary.id}). Todavía no es "
            "pública. Sigue con read_page_texts para completar o traducir sus textos."
        )

    @tool
    async def search_pages(
        runtime: ToolRuntime[AgentContext],
        title: str = "",
        site_id: int | None = None,
        template_id: int | None = None,
    ) -> str:
        """Busca, lista o cuenta páginas del CMS. Filtra por texto en el título, por sitio y por
        plantilla (el tipo de página: tour, destino, artículo...); los ids son los de
        list_creation_options. Devuelve cuántas hay en total y, de las más recientes, id, título,
        ruta, estado y sitio.
        """
        search = PageSearch(title.strip(), site_id, template_id)

        async def run(token: str) -> str:
            found = await editor.search(search, token=token)
            if not found.pages:
                return "No hay páginas así en los sitios del editor."
            lines = [f"TOTAL: {found.total}. Se muestran {len(found.pages)}:"]
            lines += [
                f"- id {p.id}: {p.title} ({p.path or 'sin ruta'}, {p.status or 'sin estado'}, "
                f"sitio {p.site})"
                for p in found.pages
            ]
            return "\n".join(lines)

        return await guarded(runtime, 0, run)

    @tool
    async def read_page_texts(page_id: int, runtime: ToolRuntime[AgentContext]) -> str:
        """Lee una página del CMS (incluido su borrador): todos sus textos, también los
        vacíos; las listas a las que se pueden agregar filas, y los componentes que se pueden
        agregar si la página no tiene plantilla. Usa las rutas y textos exactos que devuelve.
        """

        async def run(token: str) -> str:
            page, texts = await editor.read_texts(page_id, token=token)
            return render(page, texts)

        return await guarded(runtime, page_id, run)

    @tool
    async def update_page_texts(
        page_id: int, changes: list[TextChange], runtime: ToolRuntime[AgentContext]
    ) -> str:
        """Guarda textos corregidos, mejorados o redactados (también en campos vacíos) como
        BORRADOR. No publica. Úsala solo con cambios que el editor ya aprobó.
        """
        edits = [TextEdit(path=c.path, current=c.current_text, new=c.new_text) for c in changes]

        async def run(token: str) -> str:
            page = await editor.update_texts(page_id, edits, token=token)
            return saved(page, f"{len(edits)} texto(s)")

        return await guarded(runtime, page_id, run)

    @tool
    async def add_page_items(
        page_id: int,
        list_path: str,
        rows: list[dict[str, str]],
        runtime: ToolRuntime[AgentContext],
    ) -> str:
        """Agrega filas al final de una lista de la página (una pregunta frecuente, un día de
        itinerario, un elemento...) como BORRADOR. `list_path` es la ruta de la lista que dio
        read_page_texts; cada fila es un objeto {campo: texto} con los campos que indica.
        Úsala solo con filas que el editor ya aprobó.
        """

        async def run(token: str) -> str:
            page = await editor.add_rows(page_id, list_path, rows, token=token)
            return saved(page, f"{len(rows)} fila(s) nueva(s) en {list_path}")

        return await guarded(runtime, page_id, run)

    @tool
    async def add_page_component(
        page_id: int,
        component_type: str,
        fields: dict[str, str],
        runtime: ToolRuntime[AgentContext],
    ) -> str:
        """Agrega un componente al final de una página SIN plantilla, como BORRADOR.
        `component_type` y sus campos deben ser de los que read_page_texts ofrece. Para sus
        filas (p. ej. preguntas de un FAQ nuevo), vuelve a leer la página y usa add_page_items.
        Úsala solo con contenido que el editor ya aprobó.
        """

        async def run(token: str) -> str:
            page = await editor.add_component(page_id, component_type, fields, token=token)
            return saved(page, f"componente {component_type} nuevo")

        return await guarded(runtime, page_id, run)

    @tool
    async def list_creation_options(runtime: ToolRuntime[AgentContext]) -> str:
        """Sitios del editor con su idioma, plantillas y categorías de cada sitio, con los ids
        que necesitan create_page y copy_page_to_site."""

        async def run(token: str) -> str:
            options = await editor.options(token=token)
            lines = ["SITIOS:"]
            for site in options.sites:
                lines.append(f"- id {site.id}: {site.name} (idioma: {site.locale})")
                lines += [
                    f"  - categoría id {c.id}: {c.title} ({c.path or 'sin ruta'})"
                    for c in options.categories
                    if c.site == site.id
                ]
            lines.append("PLANTILLAS:")
            lines += [f"- id {t.id}: {t.name}" for t in options.templates]
            return "\n".join(lines)

        return await guarded(runtime, 0, run)

    @tool
    async def create_page(
        title: str,
        site_id: int,
        runtime: ToolRuntime[AgentContext],
        template_id: int | None = None,
        category_id: int | None = None,
    ) -> str:
        """Crea una página nueva como BORRADOR en un sitio del editor, con los componentes de su
        plantilla vacíos. El título va en el idioma del sitio y de él sale su dirección. Los ids
        son los de list_creation_options. Úsala solo cuando el editor pidió crear la página.
        """

        async def run(token: str) -> str:
            new = NewPage(title.strip(), site_id, template_id, category_id)
            return created(await editor.create(new, token=token), "página nueva")

        return await guarded(runtime, 0, run)

    @tool
    async def copy_page_to_site(
        page_id: int,
        site_id: int,
        translated_title: str,
        runtime: ToolRuntime[AgentContext],
        category_id: int | None = None,
    ) -> str:
        """Copia una página a otro sitio como BORRADOR, enlazada con la original como la misma
        página en otro idioma. Solo traduce el título, del que sale su dirección: los demás textos
        quedan en el idioma original y hay que traducirlos después en la copia. `category_id` es
        una categoría del sitio de destino. Úsala solo cuando el editor pidió llevar la página.
        """

        async def run(token: str) -> str:
            page = await editor.copy_to_site(
                page_id, site_id, translated_title, category_id, token=token
            )
            return created(page, f"copia de la página {page_id}")

        return await guarded(runtime, page_id, run)

    return [
        search_pages,
        read_page_texts,
        update_page_texts,
        add_page_items,
        add_page_component,
        list_creation_options,
        create_page,
        copy_page_to_site,
    ]
