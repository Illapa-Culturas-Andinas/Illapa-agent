from dataclasses import dataclass
from typing import Any, Literal

PageStatus = Literal["draft", "published"]


@dataclass(frozen=True)
class PageSummary:
    id: int
    title: str
    path: str | None
    status: PageStatus | None
    site: int | None


@dataclass(frozen=True)
class TextField:
    """Un texto editable de la página, ubicado por su ruta dentro del documento del CMS."""

    path: str  # p. ej. "components.2.items.0.answer"
    label: str  # p. ej. "Componente 3 (faq) > Pregunta 1 > Respuesta"
    value: str
    max_length: int | None = None


@dataclass(frozen=True)
class Page:
    """Página del CMS tal como se edita: el documento completo y sus textos editables."""

    summary: PageSummary
    document: dict[str, Any]
    updated_at: str | None


@dataclass(frozen=True)
class TextEdit:
    path: str
    current: str  # texto que el agente leyó; si ya no coincide, la edición se rechaza
    new: str


class EditRejected(ValueError):
    """La edición no se puede aplicar (ruta inválida, texto cambiado, límite excedido...)."""


class PageNotFound(LookupError):
    """La página no existe o el editor no tiene acceso a ella."""


class CmsUnauthorized(PermissionError):
    """Falta la sesión del editor en el CMS o ya no es válida."""
