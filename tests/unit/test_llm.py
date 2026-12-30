from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from illapa_agent.shared import llm
from illapa_agent.shared.config import Settings

Calls = list[tuple[str, dict[str, Any]]]


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    recorded: Calls = []
    monkeypatch.setattr(llm, "init_chat_model", lambda model, **kw: recorded.append((model, kw)))
    return recorded


def test_envia_la_temperatura_configurada(calls: Calls) -> None:
    llm.build_chat_model(settings(llm_model="anthropic:modelo", llm_temperature=0.2))
    assert calls == [("anthropic:modelo", {"temperature": 0.2})]


def test_sin_temperatura_no_la_envia(calls: Calls) -> None:
    llm.build_chat_model(settings(llm_model="openai:modelo", llm_temperature=None))
    assert calls == [("openai:modelo", {})]


@pytest.mark.parametrize(
    ("value", "expected"), [("none", None), ("None", None), ("", None), ("0.3", 0.3)]
)
def test_temperatura_desde_el_entorno(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: float | None
) -> None:
    monkeypatch.setenv("ILLAPA_LLM_TEMPERATURE", value)
    assert settings().llm_temperature == expected


def test_el_modelo_por_defecto_admite_la_configuracion_por_defecto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ILLAPA_LLM_TEMPERATURE", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "prueba")
    model: Any = llm.build_chat_model(settings())
    # langchain-anthropic rechaza aquí, sin llamar a la API, lo que el modelo no admite.
    assert "temperature" not in model._get_request_payload([HumanMessage("hola")])


def test_temperatura_por_defecto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ILLAPA_LLM_TEMPERATURE", raising=False)
    assert settings().llm_temperature is None
