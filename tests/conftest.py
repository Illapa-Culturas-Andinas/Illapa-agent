from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.orchestrator.router import RouteDecision
from illapa_agent.shared.config import Settings
from illapa_agent.shared.module import ModuleContext
from illapa_agent.shared.state import AgentState


class StubLLM:
    """LLM mínimo para pruebas: ruta fija y respuesta fija."""

    def __init__(self, route: str, reply: str = "hola") -> None:
        self.route, self.reply = route, reply

    def with_structured_output(self, _schema: Any, **_kwargs: Any) -> Any:
        route = self.route

        class _Structured:
            def invoke(self, _messages: Any) -> RouteDecision:
                return RouteDecision(route=route)

        return _Structured()

    def invoke(self, _messages: Any) -> AIMessage:
        return AIMessage(self.reply)


class EchoModule:
    def __init__(self, name: str) -> None:
        self.name, self.description = name, f"módulo {name}"

    def build_graph(self, ctx: ModuleContext) -> CompiledStateGraph:
        g = StateGraph(AgentState)
        g.add_node("answer", lambda _s: {"messages": [AIMessage(f"respuesta de {self.name}")]})
        g.add_edge(START, "answer")
        g.add_edge("answer", END)
        return g.compile(name=self.name)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]
