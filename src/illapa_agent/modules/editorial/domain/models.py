from dataclasses import dataclass, field
from typing import Any, Literal

from illapa_agent.modules.editorial.domain.schema import SchemaField

PageStatus = Literal["draft", "published"]


@dataclass(frozen=True)
class PageSummary:
    id: int
    title: str
    path: str | None
    status: PageStatus | None
    site: int | None


@dataclass(frozen=True)
class PageSearch:
    """Qué páginas buscar; lo que queda vacío no filtra."""

    title: str = ""
    site: int | None = None
    template: int | None = None  # el tipo de página: tour, destino, artículo...


@dataclass(frozen=True)
class PageResults:
    total: int  # todas las que coinciden, no solo las devueltas
    pages: list[PageSummary]


@dataclass(frozen=True)
class TextField:
    """Un texto editable de la página, ubicado por su ruta dentro del documento del CMS."""

    path: str  # p. ej. "components.2.items.0.answer"
    label: str  # p. ej. "Componente 3 (faq) > Pregunta 1 > Respuesta"
    value: str  # "" si está vacío
    max_length: int | None = None
    rich: bool = False  # texto enriquecido vacío: se llena con texto plano (párrafos)


@dataclass(frozen=True)
class ListField:
    """Lista de la página a la que se pueden agregar filas solo con texto."""

    path: str  # p. ej. "components.9.items"
    label: str
    rows: int
    max_rows: int | None
    fields: tuple[SchemaField, ...]  # campos de texto de una fila nueva


@dataclass(frozen=True)
class ComponentOption:
    """Componente del catálogo que se puede crear solo con texto (páginas sin plantilla)."""

    type: str
    label: str
    fields: tuple[SchemaField, ...]


@dataclass(frozen=True)
class PageTexts:
    texts: list[TextField]
    lists: list[ListField] = field(default_factory=list)
    template_locked: bool = True
    components: list[ComponentOption] = field(default_factory=list)


@dataclass(frozen=True)
class Page:
    """Página del CMS tal como se edita: el documento completo y sus textos editables."""

    summary: PageSummary
    document: dict[str, Any]
    updated_at: str | None


@dataclass(frozen=True)
class Site:
    id: int
    name: str
    locale: str


@dataclass(frozen=True)
class Template:
    id: int
    name: str


@dataclass(frozen=True)
class Category:
    id: int
    title: str
    path: str
    site: int


@dataclass(frozen=True)
class CreationOptions:
    """Dónde puede crear páginas el editor: solo sus sitios, con sus categorías."""

    sites: list[Site]
    templates: list[Template]
    categories: list[Category]


@dataclass(frozen=True)
class NewPage:
    title: str
    site: int
    template: int | None = None
    category: int | None = None


@dataclass(frozen=True)
class TextEdit:
    path: str
    current: str  # texto que el agente leyó; si ya no coincide, la edición se rechaza
    new: str


class EditRejected(ValueError):
    """La edición no se puede aplicar (ruta inválida, texto cambiado, límite excedido...)."""


class CopyIncomplete(RuntimeError):
    """La copia a otro sitio se creó, pero no se le pudo poner su título y su dirección."""


class PageNotFound(LookupError):
    """La página no existe o el editor no tiene acceso a ella."""


class CmsUnauthorized(PermissionError):
    """Falta la sesión del editor en el CMS o ya no es válida."""
