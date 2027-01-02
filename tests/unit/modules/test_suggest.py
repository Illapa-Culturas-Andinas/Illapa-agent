from typing import Any, cast

import httpx
import pytest
from langchain_core.messages import AIMessage

from illapa_agent.entrypoints.http import Services, build_api
from illapa_agent.modules.editorial import SuggestionRequest, suggest


class Model:
    def __init__(self, reply: str) -> None:
        self.reply, self.seen = reply, ""

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.seen = "\n".join(str(m.content) for m in messages)
        return AIMessage(self.reply)


async def ask(reply: str, **values: Any) -> tuple[str, str]:
    model = Model(reply)
    request = SuggestionRequest(**{"mode": "write", "label": "Título", "language": "pt", **values})
    return await suggest(cast(Any, model), request), model.seen


async def test_escribe_para_el_mercado_con_los_datos_de_la_pagina() -> None:
    text, seen = await ask(
        "«Trilha Salkantay»", max_length=60, context=[("Título", "Salkantay 5 dias")]
    )
    assert text == "Trilha Salkantay"
    assert "portugués de Brasil" in seen and "Salkantay 5 dias" in seen and "60" in seen


@pytest.mark.parametrize(
    ("before", "reply", "expected"),
    [
        ("El trek empieza", "en Mollepata.", " en Mollepata."),
        ("El trek empieza ", "en Mollepata.", "en Mollepata."),
        ("El trek", "El trek empieza en Mollepata.", " empieza en Mollepata."),
        ("El trek empieza en Mollepata", ".", "."),
    ],
)
async def test_continua_el_texto_sin_repetirlo(before: str, reply: str, expected: str) -> None:
    assert (await ask(reply, mode="complete", text=before))[0] == expected


async def test_no_pasa_el_limite_del_campo() -> None:
    assert (await ask("Trek Salkantay de cinco días", max_length=17))[0] == "Trek Salkantay de"
    assert (await ask("uno dos tres", mode="complete", text="hola", max_length=9))[0] == " uno"
    assert (await ask("más", mode="complete", text="lleno", max_length=5))[0] == ""


class NoCredit(Exception):
    status_code, code = 429, "insufficient_quota"


async def test_ruta_de_sugerencias() -> None:
    fail = False

    async def propose(request: SuggestionRequest) -> str:
        if fail:
            raise NoCredit
        return f"{request.mode} {request.max_length} {request.context}"

    async def resolve(token: str) -> int | None:
        return 2 if token == "ana" else None

    api = build_api(Services(cast(Any, None), None, resolve, propose, cast(Any, None)))
    body = {
        "mode": "write",
        "label": "Resumen",
        "language": "es",
        "maxLength": 300,
        "context": [{"label": "Título", "text": "Salkantay"}],
    }
    transport = httpx.ASGITransport(app=api)
    async with httpx.AsyncClient(transport=transport, base_url="http://agent") as http:
        url, ana = "/v1/suggestions", {"Authorization": "JWT ana"}
        assert (await http.post(url, json=body)).status_code == 401
        assert (await http.post(url, json=body, headers=ana)).json() == {
            "text": "write 300 [('Título', 'Salkantay')]"
        }
        bad = await http.post(url, json={**body, "language": "fr"}, headers=ana)
        assert bad.status_code == 422
        fail = True
        failed = await http.post(url, json=body, headers=ana)
        assert (failed.status_code, failed.json()) == (502, {"detail": "model_credit"})
