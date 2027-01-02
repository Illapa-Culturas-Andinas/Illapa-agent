from typing import Any, cast

import httpx

from illapa_agent.entrypoints.http import Services, build_api
from illapa_agent.modules.editorial import SeoProposal, SeoRequest, propose_seo
from illapa_agent.modules.editorial.application.seo import Question


class Model:
    """Devuelve las propuestas en orden y guarda lo que se le pidió."""

    def __init__(self, *replies: SeoProposal) -> None:
        self.replies, self.seen = list(replies), list[str]()

    def with_structured_output(self, _schema: Any, **_options: Any) -> "Model":
        return self

    async def ainvoke(self, messages: Any) -> SeoProposal:
        self.seen.append("\n".join(str(m.content) for m in messages))
        return self.replies.pop(0)


def proposal(**values: Any) -> SeoProposal:
    base = {"keyword": "salkantay trek", "title": "T", "description": "D", "excerpt": "E"}
    return SeoProposal(**{**base, **values})


async def ask(model: Model, **values: Any) -> SeoProposal:
    return await propose_seo(cast(Any, model), SeoRequest(**{"language": "en", **values}))


async def test_usa_la_pagina_las_notas_y_la_busqueda_del_equipo() -> None:
    model = Model(
        proposal(
            faq=[Question(question="Is it hard?", answer="Yes."), Question(question="x", answer="")]
        )
    )
    result = await ask(
        model,
        keyword="salkantay trek 5 days",
        notes="Hace frío en Soraypampa",
        context=[("Título", "Salkantay")],
    )
    assert result.keyword == "salkantay trek 5 days"  # la del equipo manda
    assert [q.question for q in result.faq] == ["Is it hard?"]  # sin respuesta no se propone
    for expected in ("inglés", "Soraypampa", "Título: Salkantay", "salkantay trek 5 days"):
        assert expected in model.seen[0]


async def test_si_se_pasa_de_largo_pide_acortarlo_una_vez_y_luego_recorta() -> None:
    long = "palabra " * 20
    model = Model(proposal(title=long), proposal(title="Corto"))
    assert (await ask(model)).title == "Corto"
    assert "title tiene" in model.seen[1]

    stubborn = await ask(Model(proposal(title=long), proposal(title=long)))
    assert len(stubborn.title) <= 60 and stubborn.title.endswith("palabra")


async def test_sin_preguntas_si_no_se_piden() -> None:
    model = Model(proposal(faq=[Question(question="a", answer="b")], missing=["¿Precio?", " "]))
    result = await ask(model, faq=False)
    assert result.faq == [] and result.missing == ["¿Precio?"]


async def test_ruta_de_seo() -> None:
    seen: list[SeoRequest] = []

    async def propose(request: SeoRequest) -> SeoProposal:
        seen.append(request)
        if request.notes == "falla":
            raise TimeoutError
        return proposal()

    async def resolve(token: str) -> int | None:
        return 2 if token == "ana" else None

    none = cast(Any, None)
    transport = httpx.ASGITransport(app=build_api(Services(none, None, resolve, none, propose)))
    body: dict[str, Any] = {"language": "pt", "context": [{"label": "Título", "text": "Puno"}]}
    async with httpx.AsyncClient(transport=transport, base_url="http://agent") as http:
        url, ana = "/v1/seo", {"Authorization": "JWT ana"}
        assert (await http.post(url, json=body)).status_code == 401
        assert (await http.post(url, json=body, headers=ana)).json() == proposal().model_dump()
        assert seen[0].context == [("Título", "Puno")]
        assert (await http.post(url, json={"language": "pt"}, headers=ana)).status_code == 422
        failed = await http.post(url, json={**body, "notes": "falla"}, headers=ana)
        assert (failed.status_code, failed.json()) == (502, {"detail": "model_busy"})
