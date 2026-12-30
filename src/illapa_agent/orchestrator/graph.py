from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.orchestrator.router import FALLBACK_ROUTE, Router
from illapa_agent.shared.context import AgentContext
from illapa_agent.shared.module import AgentModule, ModuleContext
from illapa_agent.shared.state import AgentState

GENERAL_PROMPT = SystemMessage(
    "Eres el asistente de contenidos de Illapa Culturas Andinas. Responde con cordialidad y "
    "brevedad. Aquí no puedes consultar ni guardar nada: no des datos de tours, destinos o cultura "
    "andina, ni digas que guardaste un cambio. Si te piden trabajar en una página de la web, pide "
    "que te digan cuál y qué quieren cambiar."
)


def build_orchestrator(
    ctx: ModuleContext,
    modules: Sequence[AgentModule],
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Grafo raíz: router -> subgrafo del módulo elegido -> END.

    Con un solo módulo no hay enrutador: él atiende todos los mensajes.
    """
    llm: BaseChatModel = ctx.llm
    builder = StateGraph(AgentState, context_schema=AgentContext)
    if len(modules) == 1:
        [only] = modules
        builder.add_node(only.name, only.build_graph(ctx))
        builder.add_edge(START, only.name)
        builder.add_edge(only.name, END)
        return builder.compile(checkpointer=checkpointer, name="illapa-orchestrator")

    builder.add_node("router", Router(llm, modules))

    def general(state: AgentState) -> dict[str, Any]:
        return {"messages": [llm.invoke([GENERAL_PROMPT, *state["messages"]])]}

    builder.add_node(FALLBACK_ROUTE, general)
    for module in modules:
        builder.add_node(module.name, module.build_graph(ctx))
        builder.add_edge(module.name, END)

    builder.add_edge(START, "router")
    builder.add_conditional_edges(
        "router",
        lambda s: s.get("route", FALLBACK_ROUTE),
        [FALLBACK_ROUTE, *(m.name for m in modules)],
    )
    builder.add_edge(FALLBACK_ROUTE, END)
    return builder.compile(checkpointer=checkpointer, name="illapa-orchestrator")
