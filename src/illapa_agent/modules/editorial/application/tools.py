from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from illapa_agent.modules.editorial.application.editor import PageEditor
from illapa_agent.modules.editorial.domain.models import (
    CmsUnauthorized,
    EditRejected,
    PageNotFound,
    TextEdit,
)
from illapa_agent.shared.context import AgentContext

NO_SESSION = (
    "No hay sesión del editor en el CMS: no se puede leer ni editar contenido. "
    "Pide al usuario que abra el asistente desde el panel del CMS."
)


class TextChange(BaseModel):
    path: str = Field(description="Ruta del campo tal como la devolvió read_page_texts")
    current_text: str = Field(description="Texto actual del campo, copiado exactamente")
    new_text: str = Field(description="Texto corregido y mejorado")


def _token(runtime: ToolRuntime[AgentContext]) -> str | None:
    context = runtime.context
    return context.cms_token if isinstance(context, AgentContext) else None


def build_tools(editor: PageEditor) -> list[BaseTool]:
    @tool
    async def search_pages(query: str, runtime: ToolRuntime[AgentContext]) -> str:
        """Busca páginas del CMS por texto en el título. Devuelve id, título, ruta y estado."""
        token = _token(runtime)
        if not token:
            return NO_SESSION
        try:
            pages = await editor.search(query, token=token)
        except CmsUnauthorized:
            return NO_SESSION
        if not pages:
            return "No hay páginas con ese título en los sitios del editor."
        return "\n".join(
            f"- id {p.id}: {p.title} ({p.path or 'sin ruta'}, {p.status or 'sin estado'})"
            for p in pages
        )

    @tool
    async def read_page_texts(page_id: int, runtime: ToolRuntime[AgentContext]) -> str:
        """Lee los textos editables de una página del CMS (incluido su borrador).

        Cada línea trae la ruta del campo, su nombre, el límite de caracteres si lo hay y el
        texto actual. Usa esas rutas y textos exactos en update_page_texts.
        """
        token = _token(runtime)
        if not token:
            return NO_SESSION
        try:
            page, texts = await editor.read_texts(page_id, token=token)
        except CmsUnauthorized:
            return NO_SESSION
        except PageNotFound:
            return f"La página {page_id} no existe o el editor no tiene acceso a ella."
        header = (
            f"Página {page.summary.id}: {page.summary.title} "
            f"({page.summary.path or 'sin ruta'}, {page.summary.status or 'sin estado'})"
        )
        if not texts:
            return f"{header}\nLa página no tiene textos editables."
        lines = [
            f"[{t.path}] {t.label}"
            + (f" (máx. {t.max_length} caracteres)" if t.max_length else "")
            + f": {t.value!r}"
            for t in texts
        ]
        return "\n".join([header, *lines])

    @tool
    async def update_page_texts(
        page_id: int, changes: list[TextChange], runtime: ToolRuntime[AgentContext]
    ) -> str:
        """Guarda textos corregidos de una página como BORRADOR en el CMS.

        No publica: la versión publicada no cambia hasta que una persona la publique desde el
        CMS. Úsala solo después de que el editor haya aprobado los cambios propuestos.
        """
        token = _token(runtime)
        if not token:
            return NO_SESSION
        edits = [TextEdit(path=c.path, current=c.current_text, new=c.new_text) for c in changes]
        try:
            page = await editor.update_texts(page_id, edits, token=token)
        except CmsUnauthorized:
            return NO_SESSION
        except PageNotFound:
            return f"La página {page_id} no existe o el editor no tiene acceso a ella."
        except EditRejected as error:
            return f"No se guardó ningún cambio: {error}"
        return (
            f"Guardado como borrador: {len(edits)} texto(s) de «{page.summary.title}». "
            "La versión publicada no cambió; el editor debe revisarlo y publicarlo en el CMS."
        )

    return [search_pages, read_page_texts, update_page_texts]
