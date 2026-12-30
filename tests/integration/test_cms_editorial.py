"""Edición contra el CMS real (Payload de `Pagina-Illapa`), con la sesión de un editor.

Necesitan el CMS en marcha con el contenido de ejemplo (`pnpm seed`) y un editor de un solo
sitio (SEED_EDITOR_EMAIL / SEED_EDITOR_PASSWORD):

    ILLAPA_TEST_CMS_URL=http://localhost:3001
    ILLAPA_TEST_CMS_EMAIL=editor@example.com
    ILLAPA_TEST_CMS_PASSWORD=...

Escriben borradores en el CMS: úselas solo contra una base de pruebas. Sin las variables, se
omiten.
"""

import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest

from illapa_agent.modules.editorial.application.editor import PageEditor
from illapa_agent.modules.editorial.domain.models import (
    EditRejected,
    NewPage,
    PageNotFound,
    PageSearch,
    PageSummary,
    TextEdit,
)
from illapa_agent.modules.editorial.infrastructure.payload_pages import PayloadPagesRepository
from illapa_agent.shared.config import Settings

CMS_URL = os.environ.get("ILLAPA_TEST_CMS_URL")
EMAIL = os.environ.get("ILLAPA_TEST_CMS_EMAIL")
PASSWORD = os.environ.get("ILLAPA_TEST_CMS_PASSWORD")
pytestmark = pytest.mark.skipif(
    not (CMS_URL and EMAIL and PASSWORD), reason="CMS de pruebas no configurado"
)


@pytest.fixture
async def session() -> AsyncIterator[tuple[httpx.AsyncClient, str, list[int]]]:
    async with httpx.AsyncClient(base_url=str(CMS_URL), timeout=30) as client:
        response = await client.post(
            "/api/users/login", json={"email": EMAIL, "password": PASSWORD}
        )
        response.raise_for_status()
        body = response.json()
        sites = [s["id"] if isinstance(s, dict) else s for s in body["user"]["sites"]]
        yield client, body["token"], sites


def _editor(client: httpx.AsyncClient) -> PageEditor:
    settings = Settings(_env_file=None, cms_base_url=str(CMS_URL))  # type: ignore[call-arg]
    return PageEditor(PayloadPagesRepository(settings, client=client))


async def _published(client: httpx.AsyncClient, token: str, page_id: int) -> dict[str, Any]:
    response = await client.get(
        f"/api/pages/{page_id}", params={"depth": 0}, headers={"Authorization": f"JWT {token}"}
    )
    response.raise_for_status()
    return response.json()


async def _tours(editor: PageEditor, title: str, token: str) -> list[PageSummary]:
    """Solo tours: también hay destinos y guías con el mismo nombre."""
    options = await editor.options(token=token)
    [tour] = [t.id for t in options.templates if t.name == "Tour"]
    return (await editor.search(PageSearch(title, template=tour), token=token)).pages


async def test_lee_y_guarda_como_borrador_sin_tocar_lo_publicado(
    session: tuple[httpx.AsyncClient, str, list[int]],
) -> None:
    client, token, sites = session
    editor = _editor(client)

    pages = await _tours(editor, "Salkantay", token)
    assert pages and all(p.site in sites for p in pages)
    page_id = pages[0].id

    before = await _published(client, token, page_id)
    _, page_texts = await editor.read_texts(page_id, token=token)
    texts = page_texts.texts
    faq = next(t for t in texts if t.path.endswith(".answer"))
    assert any(t.path == "title" for t in texts)
    assert not any(t.path in {"slug", "path"} or t.path.endswith(".url") for t in texts)

    new_answer = faq.value.rstrip(".") + " (revisado por el agente)."
    saved = await editor.update_texts(
        page_id, [TextEdit(faq.path, faq.value, new_answer)], token=token
    )
    assert saved.summary.status == "draft"

    _, after = await editor.read_texts(page_id, token=token)
    assert next(t for t in after.texts if t.path == faq.path).value == new_answer
    # Lo publicado sigue igual hasta que una persona publique el borrador.
    published = await _published(client, token, page_id)
    assert published["_status"] == "published"
    assert published["components"] == before["components"]

    # Volver a enviar el texto viejo como «actual» se rechaza: ya cambió.
    with pytest.raises(EditRejected, match="cambió"):
        await editor.update_texts(page_id, [TextEdit(faq.path, faq.value, "x")], token=token)

    # Restaura el texto original (sigue siendo borrador).
    await editor.update_texts(page_id, [TextEdit(faq.path, new_answer, faq.value)], token=token)


async def _draft(client: httpx.AsyncClient, token: str, page_id: int) -> dict[str, Any]:
    response = await client.get(
        f"/api/pages/{page_id}",
        params={"depth": 0, "draft": "true"},
        headers={"Authorization": f"JWT {token}"},
    )
    response.raise_for_status()
    return response.json()


async def test_completa_vacios_y_agrega_filas_en_el_borrador(
    session: tuple[httpx.AsyncClient, str, list[int]],
) -> None:
    client, token, _ = session
    editor = _editor(client)
    [page, *_] = await _tours(editor, "Salkantay", token)
    published_before = await _published(client, token, page.id)
    draft_before = await _draft(client, token, page.id)
    try:
        _, texts = await editor.read_texts(page.id, token=token)
        empty = next(t for t in texts.texts if not t.value and ".days." in t.path)
        faq = next(item for item in texts.lists if item.fields[0].name == "question")
        days = next(item for item in texts.lists if item.path.endswith(".days"))

        await editor.update_texts(
            page.id, [TextEdit(empty.path, "", "Texto de prueba del agente.")], token=token
        )
        await editor.add_rows(
            page.id,
            faq.path,
            [{"question": "¿Pregunta de prueba?", "answer": "Respuesta de prueba."}],
            token=token,
        )
        await editor.add_rows(page.id, days.path, [{"title": "Día de prueba"}], token=token)

        _, after = await editor.read_texts(page.id, token=token)
        values = {t.path: t.value for t in after.texts}
        assert values[empty.path] == "Texto de prueba del agente."
        assert values[f"{faq.path}.{faq.rows}.question"] == "¿Pregunta de prueba?"
        assert values[f"{days.path}.{days.rows}.title"] == "Día de prueba"
        # El CMS validó y guardó las filas (con ids propios) sin publicarlas.
        assert await _published(client, token, page.id) == published_before
        with pytest.raises(EditRejected, match="plantilla"):
            await editor.add_component(page.id, "faq", {"heading": "x"}, token=token)
    finally:
        restore = await client.patch(
            f"/api/pages/{page.id}",
            params={"draft": "true"},
            json={"components": draft_before["components"], "_status": "draft"},
            headers={"Authorization": f"JWT {token}"},
        )
        restore.raise_for_status()


async def test_el_editor_no_ve_paginas_de_otros_sitios(
    session: tuple[httpx.AsyncClient, str, list[int]],
) -> None:
    client, token, _ = session
    editor = _editor(client)
    visible = {p.id for p in (await editor.search(PageSearch(), token=token)).pages}
    # Páginas de otros sitios: los ids que el editor no ve en su listado.
    other = next(i for i in range(1, 200) if i not in visible)
    with pytest.raises(PageNotFound):
        await editor.read_texts(other, token=token)


async def test_sesion_invalida(session: tuple[httpx.AsyncClient, str, list[int]]) -> None:
    client, _, _ = session
    from illapa_agent.modules.editorial.domain.models import CmsUnauthorized

    with pytest.raises(CmsUnauthorized):
        await _editor(client).read_texts(1, token="token-invalido")


async def test_crea_un_borrador_en_su_sitio_y_no_en_otro(
    session: tuple[httpx.AsyncClient, str, list[int]],
) -> None:
    client, token, sites = session
    editor = _editor(client)
    options = await editor.options(token=token)
    assert {s.id for s in options.sites} == set(sites) and options.templates

    title = f"Página del agente {uuid4().hex[:8]}"
    page = await editor.create(
        NewPage(title, sites[0], template=options.templates[0].id), token=token
    )
    try:
        assert page.summary.status == "draft" and page.summary.site == sites[0]
        _, texts = await editor.read_texts(page.summary.id, token=token)
        assert texts.template_locked and any(t.path.startswith("components.") for t in texts.texts)
        with pytest.raises(EditRejected):
            await editor.copy_to_site(page.summary.id, 999_999, "X", None, token=token)
    finally:
        await client.delete(
            f"/api/pages/{page.summary.id}", headers={"Authorization": f"JWT {token}"}
        )
