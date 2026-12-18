"""Textos editables de una página de Payload y aplicación de ediciones.

Solo son editables los campos de prosa del catálogo de componentes del CMS (títulos, textos,
respuestas, citas...) y los nodos de texto del texto enriquecido (Lexical). Quedan fuera
enlaces, rutas, slugs, nombres propios, cifras, monedas, fechas e identificadores: el agente
mejora la redacción, no cambia datos.
"""

import copy
from typing import Any

from illapa_agent.modules.editorial.domain.models import EditRejected, TextEdit, TextField

# Campos de prosa (por nombre) en `apps/cms/src/catalog` y `collections/pages`.
FIELD_LABELS: dict[str, str] = {
    "title": "Título",
    "kicker": "Entradilla",
    "heading": "Título",
    "text": "Texto",
    "label": "Texto",
    "caption": "Pie",
    "summary": "Resumen",
    "excerpt": "Resumen",
    "question": "Pregunta",
    "answer": "Respuesta",
    "quote": "Cita",
    "description": "Descripción",
    "note": "Nota",
    "badge": "Etiqueta",
    "role": "Cargo",
    "cells": "Celdas",
    "route": "Recorrido",
    "meals": "Comidas",
    "accommodation": "Alojamiento",
    "difficulty": "Dificultad",
}

CONTAINER_LABELS: dict[str, str] = {
    "components": "Componente",
    "seo": "SEO",
    "byline": "Autoría",
    "items": "Elemento",
    "buttons": "Botón",
    "rows": "Fila",
    "days": "Día",
    "plans": "Plan",
    "members": "Persona",
    "cards": "Tarjeta",
    "included": "Incluye",
    "excluded": "No incluye",
    "button": "Botón",
}

# Límites que impone el CMS (maxLength); la web y los buscadores dependen de ellos.
MAX_LENGTH_BY_PATH: dict[tuple[str, ...], int] = {
    ("excerpt",): 300,
    ("seo", "title"): 70,
    ("seo", "description"): 170,
}
MAX_LENGTH_BY_FIELD: dict[str, int] = {"badge": 24}

# Campos de resumen y SEO que se listan siempre, aunque estén vacíos o la página aún no los
# tenga: el agente puede redactarlos desde cero (son los que más pesan en los buscadores).
SUMMARY_FIELDS: dict[tuple[str, ...], str] = {
    ("excerpt",): "Resumen",
    ("seo", "title"): "SEO > Título para buscadores",
    ("seo", "description"): "SEO > Descripción para buscadores",
}

# Subárboles que no son contenido de la página.
SKIPPED_KEYS = {"version", "site", "template", "category", "topics", "image", "media"}

Path = tuple[str | int, ...]


def path_to_str(path: Path) -> str:
    return ".".join(str(p) for p in path)


def _parse(path: str) -> Path:
    if not path or path.strip() != path:
        raise EditRejected(f"Ruta inválida: {path!r}")
    return tuple(int(p) if p.isdigit() else p for p in path.split("."))


def _is_text_node(parent: dict[str, Any]) -> bool:
    # En Lexical, el texto vive en nodos {"type": "text", "text": "..."}.
    return parent.get("type") == "text"


def _editable(parent: dict[str, Any], key: str) -> bool:
    if key not in FIELD_LABELS:
        return False
    if "type" in parent and isinstance(parent.get("type"), str):
        # Dentro de texto enriquecido solo cuentan los nodos de texto.
        return key == "text" and _is_text_node(parent)
    return True


def _max_length(path: Path) -> int | None:
    names = tuple(p for p in path if isinstance(p, str))
    if names in MAX_LENGTH_BY_PATH:
        return MAX_LENGTH_BY_PATH[names]
    return MAX_LENGTH_BY_FIELD.get(names[-1]) if names else None


def _label(document: dict[str, Any], path: Path) -> str:
    summary = SUMMARY_FIELDS.get(tuple(str(p) for p in path))
    if summary:
        return summary
    parts: list[str] = []
    node: Any = document
    in_rich_text = False
    for i, step in enumerate(path):
        child = node[step]
        if isinstance(step, int):
            container = path[i - 1] if i else ""
            if container == "components" and isinstance(child, dict):
                parts.append(f"Componente {step + 1} ({child.get('blockType', '?')})")
            elif container == "children" or in_rich_text:
                pass
            else:
                name = CONTAINER_LABELS.get(str(container), str(container))
                parts.append(f"{name} {step + 1}")
        elif step == "root":
            in_rich_text = True
            parts.append("Texto enriquecido")
        elif i == len(path) - 1:
            if not in_rich_text:
                parts.append(FIELD_LABELS.get(step, step))
        elif step in CONTAINER_LABELS and not isinstance(child, list):
            parts.append(CONTAINER_LABELS[step])
        node = child
    if in_rich_text:
        # Posición del fragmento dentro del texto enriquecido: párrafo y fragmento.
        indexes = [p for p in path[path.index("root") :] if isinstance(p, int)]
        if indexes:
            parts.append("Párrafo " + ".".join(str(n + 1) for n in indexes))
    return " > ".join(parts)


def extract_texts(document: dict[str, Any]) -> list[TextField]:
    """Textos editables, en el orden en que aparecen en la página.

    Los textos vacíos se omiten, salvo los de `SUMMARY_FIELDS`, que se listan siempre (con
    valor "" si están vacíos o no existen) para poder redactarlos.
    """
    found: list[TextField] = []

    def walk(node: Any, path: Path) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key.startswith("_") or key in SKIPPED_KEYS:
                    continue
                child_path = (*path, key)
                if isinstance(value, str):
                    if value.strip() and _editable(node, key):
                        found.append(
                            TextField(
                                path=path_to_str(child_path),
                                label=_label(document, child_path),
                                value=value,
                                max_length=_max_length(child_path),
                            )
                        )
                else:
                    walk(value, child_path)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, (*path, index))

    walk(document, ())
    listed = {f.path for f in found}
    for path, label in SUMMARY_FIELDS.items():
        if path_to_str(path) not in listed:
            found.append(
                TextField(
                    path=path_to_str(path),
                    label=f"{label} (vacío)",
                    value="",
                    max_length=_max_length(path),
                )
            )
    return found


def apply_edits(document: dict[str, Any], edits: list[TextEdit]) -> tuple[dict[str, Any], set[str]]:
    """Aplica las ediciones a una copia del documento.

    Devuelve la copia y los campos de primer nivel que cambiaron (los que hay que enviar al
    CMS). Rechaza el lote entero si alguna edición apunta a un campo no editable, si el texto
    actual ya no es el que leyó el agente o si excede el límite del campo.
    """
    if not edits:
        raise EditRejected("No hay cambios que aplicar")
    editable = {f.path: f for f in extract_texts(document)}
    paths = [e.path for e in edits]
    if len(set(paths)) != len(paths):
        raise EditRejected("Hay más de un cambio para el mismo campo")

    updated = copy.deepcopy(document)
    touched: set[str] = set()
    for edit in edits:
        parsed = _parse(edit.path)
        field = editable.get(edit.path)
        if field is None:
            raise EditRejected(f"El campo {edit.path!r} no existe o no es un texto editable")
        if field.value != edit.current:
            raise EditRejected(
                f"El texto de {edit.path!r} cambió desde que se leyó; vuelva a leer la página"
            )
        # Sin recortar espacios: en el texto enriquecido separan fragmentos con formato.
        new = edit.new
        if not new.strip():
            raise EditRejected(f"El texto nuevo de {edit.path!r} está vacío")
        if field.max_length is not None and len(new) > field.max_length:
            raise EditRejected(
                f"{field.label}: {len(new)} caracteres, el máximo es {field.max_length}"
            )
        parent: Any = updated
        for step in parsed[:-1]:
            # Un grupo aún sin datos (p. ej. `seo` nulo) se crea al escribir su primer campo.
            if isinstance(step, str) and not isinstance(parent.get(step), dict | list):
                parent[step] = {}
            parent = parent[step]
        parent[parsed[-1]] = new
        touched.add(str(parsed[0]))
    return updated, touched
