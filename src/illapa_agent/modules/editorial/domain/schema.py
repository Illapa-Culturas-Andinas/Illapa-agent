"""Esquema de las páginas tal como lo publica el CMS en `GET /api/assistant/schema`.

El CMS lo deriva de su configuración de Payload: qué campos tiene una página, qué campos
tiene cada componente del catálogo y qué listas admiten filas. Con él el agente ve los campos
vacíos y sabe qué puede agregar sin copiar la definición del CMS.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

FieldType = Literal["text", "textarea", "richText", "array", "group", "blocks", "other"]

# Campos de prosa (por nombre): lo único que el agente redacta. Quedan fuera enlaces, rutas,
# slugs, nombres de personas, cifras, monedas, altitudes e identificadores.
PROSE_FIELDS = frozenset(
    {
        "title",
        "kicker",
        "heading",
        "text",
        "label",
        "caption",
        "summary",
        "excerpt",
        "keyword",
        "question",
        "answer",
        "quote",
        "description",
        "note",
        "badge",
        "role",
        "cells",
        "route",
        "meals",
        "accommodation",
        "difficulty",
        "body",
    }
)
TEXT_TYPES = frozenset({"text", "textarea", "richText"})
# Campos internos de todo componente: posición en la plantilla, visibilidad e ids.
STRUCTURAL_FIELDS = frozenset({"id", "slotId", "hidden", "blockName"})


@dataclass(frozen=True)
class SchemaField:
    name: str
    type: FieldType
    label: str = ""
    required: bool = False
    max_length: int | None = None
    max_rows: int | None = None
    fields: tuple["SchemaField", ...] = ()
    blocks: tuple[str, ...] = ()

    @property
    def is_prose(self) -> bool:
        return self.type in TEXT_TYPES and self.name in PROSE_FIELDS

    @property
    def row_fields(self) -> tuple["SchemaField", ...]:
        """Campos de prosa de una fila de esta lista."""
        return tuple(f for f in self.fields if f.is_prose)

    @property
    def rows_addable(self) -> bool:
        """Se pueden agregar filas con solo texto: sus campos obligatorios son todos de prosa."""
        return (
            self.type == "array"
            and bool(self.row_fields)
            and all(f.is_prose for f in self.fields if f.required)
        )


@dataclass(frozen=True)
class ComponentSchema:
    type: str
    label: str
    fields: tuple[SchemaField, ...]

    @property
    def writable(self) -> tuple[SchemaField, ...]:
        """Campos de texto que el agente puede llenar al crear el componente."""
        return tuple(f for f in self.fields if f.is_prose)

    @property
    def addable(self) -> bool:
        """Tiene sentido crearlo con solo texto: todo su contenido es prosa o listas de prosa.

        Quedan fuera los que dependen de imágenes, enlaces, cifras o coordenadas (portada,
        galería, imagen, vídeo, mapa, datos del tour...): el agente no los inventa.
        """
        content = [f for f in self.fields if f.name not in STRUCTURAL_FIELDS]
        return bool(self.writable) and all(f.is_prose or f.rows_addable for f in content)


@dataclass(frozen=True)
class PageSchema:
    page: tuple[SchemaField, ...]
    components: dict[str, ComponentSchema] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any], language: str = "es") -> "PageSchema":
        return cls(
            page=tuple(_field(f, language) for f in data.get("page", [])),
            components={
                name: ComponentSchema(
                    type=name,
                    label=_label(spec.get("label"), language) or name,
                    fields=tuple(_field(f, language) for f in spec.get("fields", [])),
                )
                for name, spec in data.get("components", {}).items()
            },
        )


def _label(value: Any, language: str) -> str:
    if isinstance(value, dict):
        return str(value.get(language) or value.get("es") or "")
    return str(value or "")


def _field(data: dict[str, Any], language: str) -> SchemaField:
    kind = data.get("type")
    return SchemaField(
        name=str(data["name"]),
        type=kind
        if kind in {"text", "textarea", "richText", "array", "group", "blocks"}
        else "other",
        label=_label(data.get("label"), language),
        required=bool(data.get("required")),
        max_length=data.get("maxLength"),
        max_rows=data.get("maxRows"),
        fields=tuple(_field(f, language) for f in data.get("fields", [])),
        blocks=tuple(data.get("blocks", [])),
    )
