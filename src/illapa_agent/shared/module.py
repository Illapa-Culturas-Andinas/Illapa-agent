from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.shared.config import Settings


@dataclass(frozen=True)
class ModuleContext:
    """Dependencias que el composition root entrega a cada módulo."""

    settings: Settings
    llm: BaseChatModel


class AgentModule(Protocol):
    """Contrato público de un módulo de negocio.

    El orquestador solo conoce este contrato; nunca importa módulos concretos.
    """

    name: str
    description: str

    def build_graph(self, ctx: ModuleContext) -> CompiledStateGraph[Any, Any, Any, Any]: ...
