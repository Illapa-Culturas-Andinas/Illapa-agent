from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from pydantic import BaseModel, Field

from illapa_agent.shared.module import AgentModule
from illapa_agent.shared.state import AgentState

FALLBACK_ROUTE = "general"


class RouteDecision(BaseModel):
    route: str = Field(description="Nombre del módulo que debe atender el último mensaje")


class Router:
    """Nodo que clasifica el último mensaje y fija `state["route"]`."""

    def __init__(self, llm: BaseChatModel, modules: Sequence[AgentModule]) -> None:
        self._valid = {m.name for m in modules} | {FALLBACK_ROUTE}
        catalog = "\n".join(f"- {m.name}: {m.description}" for m in modules)
        self._prompt = SystemMessage(
            "Eres el enrutador de Illapa Culturas Andinas. Elige el módulo adecuado.\n"
            f"{catalog}\n- {FALLBACK_ROUTE}: saludo o consulta que no encaja en otro módulo.\n"
            "Responde solo con el nombre del módulo."
        )
        self._structured = llm.with_structured_output(RouteDecision, method="json_schema")

    def __call__(self, state: AgentState) -> dict[str, Any]:
        decision = self._structured.invoke([self._prompt, *state["messages"]])
        name = decision.route if isinstance(decision, RouteDecision) else FALLBACK_ROUTE
        return {"route": name if name in self._valid else FALLBACK_ROUTE}
