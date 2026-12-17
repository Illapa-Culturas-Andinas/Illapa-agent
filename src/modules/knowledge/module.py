from langchain.agents import create_agent
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.modules.knowledge.application.tools import build_tools
from illapa_agent.modules.knowledge.infrastructure.in_memory_retriever import (
    InMemoryKnowledgeRetriever,
)
from illapa_agent.shared.module import ModuleContext

SYSTEM_PROMPT = (
    "Eres el especialista cultural de Illapa Culturas Andinas. Usa search_knowledge y cita "
    "la fuente. Si no hay información, dilo; no inventes datos históricos ni citas."
)


class KnowledgeModule:
    name = "knowledge"
    description = "Cultura, historia y tradiciones andinas; preguntas sobre artículos del blog."

    def build_graph(self, ctx: ModuleContext) -> CompiledStateGraph:
        return create_agent(
            ctx.llm,
            tools=build_tools(InMemoryKnowledgeRetriever()),
            system_prompt=SYSTEM_PROMPT,
            name=self.name,
        )
