from typing import Any, cast

from langchain_core.messages import HumanMessage

from illapa_agent.bootstrap import registered_modules
from illapa_agent.orchestrator import build_orchestrator
from illapa_agent.shared.module import ModuleContext
from tests.conftest import EchoModule, StubLLM


def _run(route: str, settings: Any) -> dict[str, Any]:
    ctx = ModuleContext(settings=settings, llm=cast(Any, StubLLM(route)))
    app = build_orchestrator(ctx, [EchoModule("catalog"), EchoModule("knowledge")])
    return app.invoke({"messages": [HumanMessage("¿Qué tours hay en Cusco?")]})


def test_routes_to_selected_module(settings: Any) -> None:
    result = _run("catalog", settings)
    assert result["route"] == "catalog"
    assert result["messages"][-1].content == "respuesta de catalog"


def test_unknown_route_falls_back_to_general(settings: Any) -> None:
    result = _run("inexistente", settings)
    assert result["route"] == "general"


def test_con_un_solo_modulo_atiende_todo_sin_enrutador(settings: Any) -> None:
    ctx = ModuleContext(settings=settings, llm=cast(Any, StubLLM("general")))
    app = build_orchestrator(ctx, [EchoModule("editorial")])
    result = app.invoke({"messages": [HumanMessage("Hola")]})
    assert result["messages"][-1].content == "respuesta de editorial"


def test_el_chat_del_cms_solo_usa_el_editor() -> None:
    assert [module.name for module in registered_modules()] == ["editorial"]
