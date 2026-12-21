"""Textos editables de una página de Payload, guiados por el esquema del CMS.

Solo se redactan campos de prosa (`PROSE_FIELDS`): títulos, textos, preguntas y respuestas,
botones, SEO, resumen y texto enriquecido. Se listan también los vacíos, para completarlos.
Enlaces, rutas, slugs, nombres de personas, cifras, monedas, fechas e ids no se tocan.

Además de editar textos se pueden agregar filas a una lista (una pregunta frecuente, un día
de itinerario...) y, en páginas sin plantilla, componentes nuevos; en ambos casos solo si
todos sus campos obligatorios son de prosa: el agente no inventa enlaces, cifras ni imágenes.
"""

import copy
from typing import Any

from illapa_agent.modules.editorial.domain.models import (
    ComponentOption,
    EditRejected,
    ListField,
    PageTexts,
    TextEdit,
    TextField,
)
from illapa_agent.modules.editorial.domain.schema import PageSchema, SchemaField

Path = tuple[str | int, ...]
SEP = " > "


def path_to_str(path: Path) -> str:
    return ".".join(str(p) for p in path)


def _parse(path: str) -> Path:
    if not path or path.strip() != path:
        raise EditRejected(f"Ruta inválida: {path!r}")
    return tuple(int(p) if p.isdigit() else p for p in path.split("."))


# --- Texto enriquecido (Lexical) ----------------------------------------------------------


def lexical_from_text(text: str) -> dict[str, Any]:
    """Texto plano a texto enriquecido: un párrafo por bloque separado por una línea en blanco."""

    def text_node(value: str) -> dict[str, Any]:
        return {
            "type": "text",
            "text": value,
            "format": 0,
            "detail": 0,
            "mode": "normal",
            "style": "",
            "version": 1,
        }

    base = {"direction": "ltr", "format": "", "indent": 0, "version": 1}
    paragraphs = []
    for block in (b.strip() for b in text.replace("\r\n", "\n").split("\n\n")):
        if not block:
            continue
        children: list[dict[str, Any]] = []
        for i, line in enumerate(block.split("\n")):
            if i:
                children.append({"type": "linebreak", "version": 1})
            children.append(text_node(line))
        paragraphs.append({**base, "type": "paragraph", "textFormat": 0, "children": children})
    return {"root": {**base, "type": "root", "children": paragraphs}}


def _text_nodes(node: Any, path: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    if isinstance(node, dict):
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            if node["text"].strip():
                found.append(((*path, "text"), node["text"]))
            return found
        for index, child in enumerate(node.get("children") or []):
            found += _text_nodes(child, (*path, "children", index))
    return found


# --- Lectura ------------------------------------------------------------------------------


def extract(document: dict[str, Any], schema: PageSchema) -> PageTexts:
    texts: list[TextField] = []
    lists: list[ListField] = []

    def walk(fields: tuple[SchemaField, ...], data: Any, path: Path, labels: list[str]) -> None:
        data = data if isinstance(data, dict) else {}
        for f in fields:
            value = data.get(f.name)
            here = (*path, f.name)
            label = SEP.join([*labels, f.label or f.name])
            if f.type in ("text", "textarea") and f.is_prose:
                filled = isinstance(value, str) and bool(value)
                texts.append(
                    TextField(
                        path=path_to_str(here),
                        label=label if filled else f"{label} (vacío)",
                        value=value if isinstance(value, str) else "",
                        max_length=f.max_length,
                    )
                )
            elif f.type == "richText" and f.is_prose:
                root = value.get("root") if isinstance(value, dict) else None
                nodes = _text_nodes(root, (*here, "root"))
                if not nodes:
                    texts.append(TextField(path_to_str(here), f"{label} (vacío)", "", rich=True))
                for node_path, text in nodes:
                    position = [p + 1 for p in node_path[len(here) :] if isinstance(p, int)]
                    fragment = "Párrafo " + ".".join(map(str, position))
                    texts.append(TextField(path_to_str(node_path), f"{label}{SEP}{fragment}", text))
            elif f.type == "group":
                walk(f.fields, value, here, [*labels, f.label or f.name])
            elif f.type == "array":
                rows = value if isinstance(value, list) else []
                for index, row in enumerate(rows):
                    walk(
                        f.fields, row, (*here, index), [*labels, f"{f.label or f.name} {index + 1}"]
                    )
                if f.rows_addable:
                    lists.append(
                        ListField(
                            path=path_to_str(here),
                            label=label,
                            rows=len(rows),
                            max_rows=f.max_rows,
                            fields=f.row_fields,
                        )
                    )
            elif f.type == "blocks":
                for index, block in enumerate(value if isinstance(value, list) else []):
                    if not isinstance(block, dict):
                        continue
                    component = schema.components.get(str(block.get("blockType")))
                    if component is None:
                        continue
                    name = f"Componente {index + 1} ({component.label})"
                    if block.get("hidden"):
                        name += " [oculto]"
                    walk(component.fields, block, (*here, index), [name])

    walk(schema.page, document, (), [])
    locked = bool(document.get("template"))
    options = (
        []
        if locked
        else [
            ComponentOption(type=c.type, label=c.label, fields=c.writable)
            for c in schema.components.values()
            if c.addable
        ]
    )
    return PageTexts(texts=texts, lists=lists, template_locked=locked, components=options)


# --- Escritura ----------------------------------------------------------------------------


def _check_text(label: str, value: str, max_length: int | None) -> None:
    if max_length is not None and len(value) > max_length:
        raise EditRejected(f"{label}: {len(value)} caracteres, el máximo es {max_length}")


def apply_edits(
    document: dict[str, Any], schema: PageSchema, edits: list[TextEdit]
) -> tuple[dict[str, Any], set[str]]:
    """Aplica ediciones de texto a una copia del documento.

    Devuelve la copia y los campos de primer nivel que cambiaron (los que hay que enviar al
    CMS). Rechaza el lote entero si alguna edición apunta a un campo no editable, si el texto
    actual ya no es el que leyó el agente o si excede el límite del campo.
    """
    if not edits:
        raise EditRejected("No hay cambios que aplicar")
    editable = {f.path: f for f in extract(document, schema).texts}
    paths = [e.path for e in edits]
    if len(set(paths)) != len(paths):
        raise EditRejected("Hay más de un cambio para el mismo campo")

    updated = copy.deepcopy(document)
    touched: set[str] = set()
    for edit in edits:
        parsed = _parse(edit.path)
        current = editable.get(edit.path)
        if current is None:
            raise EditRejected(f"El campo {edit.path!r} no existe o no es un texto editable")
        if current.value != edit.current:
            raise EditRejected(
                f"El texto de {edit.path!r} cambió desde que se leyó; vuelva a leer la página"
            )
        # Sin recortar espacios: en el texto enriquecido separan fragmentos con formato.
        if not edit.new.strip():
            raise EditRejected(f"El texto nuevo de {edit.path!r} está vacío")
        _check_text(current.label, edit.new, current.max_length)
        parent: Any = updated
        for step in parsed[:-1]:
            # Un grupo aún sin datos (p. ej. `seo` nulo) se crea al escribir su primer campo.
            if isinstance(step, str) and not isinstance(parent.get(step), dict | list):
                parent[step] = {}
            parent = parent[step]
        parent[parsed[-1]] = lexical_from_text(edit.new) if current.rich else edit.new
        touched.add(str(parsed[0]))
    return updated, touched


def _values(fields: tuple[SchemaField, ...], values: dict[str, str], where: str) -> dict[str, Any]:
    allowed = {f.name: f for f in fields}
    unknown = sorted(set(values) - set(allowed))
    if unknown:
        raise EditRejected(f"{where}: campos no permitidos {unknown}; solo {sorted(allowed)}")
    out: dict[str, Any] = {}
    for f in fields:
        value = values.get(f.name, "")
        if not isinstance(value, str):
            raise EditRejected(f"{where}: el campo {f.name!r} debe ser texto")
        if not value.strip():
            if f.required:
                raise EditRejected(f"{where}: falta el campo obligatorio {f.name!r}")
            continue
        _check_text(f"{where}{SEP}{f.label or f.name}", value, f.max_length)
        out[f.name] = lexical_from_text(value) if f.type == "richText" else value
    if not out:
        raise EditRejected(f"{where}: no hay ningún texto")
    return out


def add_rows(
    document: dict[str, Any], schema: PageSchema, list_path: str, rows: list[dict[str, str]]
) -> tuple[dict[str, Any], set[str]]:
    """Agrega filas al final de una lista de la página (p. ej. `components.9.items`)."""
    if not rows:
        raise EditRejected("No hay filas que agregar")
    target = next((f for f in extract(document, schema).lists if f.path == list_path), None)
    if target is None:
        raise EditRejected(f"{list_path!r} no es una lista a la que se puedan agregar filas")
    if target.max_rows is not None and target.rows + len(rows) > target.max_rows:
        raise EditRejected(
            f"{target.label}: tiene {target.rows} filas y admite {target.max_rows} como máximo"
        )
    new_rows = [
        _values(target.fields, row, f"{target.label}, fila nueva {i + 1}")
        for i, row in enumerate(rows)
    ]
    updated = copy.deepcopy(document)
    parsed = _parse(list_path)
    parent: Any = updated
    for step in parsed[:-1]:
        if isinstance(step, str) and not isinstance(parent.get(step), dict | list):
            parent[step] = {}
        parent = parent[step]
    if not isinstance(parent.get(parsed[-1]), list):
        parent[parsed[-1]] = []
    parent[parsed[-1]].extend(new_rows)
    return updated, {str(parsed[0])}


def add_component(
    document: dict[str, Any], schema: PageSchema, block_type: str, values: dict[str, str]
) -> tuple[dict[str, Any], set[str]]:
    """Agrega un componente al final de una página sin plantilla."""
    page = extract(document, schema)
    if page.template_locked:
        raise EditRejected(
            "La página usa una plantilla: sus componentes los fija la plantilla y no se "
            "pueden agregar desde aquí"
        )
    option = next((c for c in page.components if c.type == block_type), None)
    if option is None:
        raise EditRejected(
            f"No se puede crear un componente {block_type!r} solo con texto; "
            f"opciones: {sorted(c.type for c in page.components)}"
        )
    block = {"blockType": block_type, **_values(option.fields, values, option.label)}
    updated = copy.deepcopy(document)
    if not isinstance(updated.get("components"), list):
        updated["components"] = []
    updated["components"].append(block)
    return updated, {"components"}
