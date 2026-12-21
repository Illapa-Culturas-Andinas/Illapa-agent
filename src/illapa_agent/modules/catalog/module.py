from langchain.agents import create_agent
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.modules.catalog.application.tools import build_tools
from illapa_agent.modules.catalog.infrastructure.payload_repository import (
    PayloadCatalogRepository,
)
from illapa_agent.shared.module import ModuleContext

SYSTEM_PROMPT = (
    "Eres el especialista en catálogo de Illapa Culturas Andinas. Usa search_catalog para "
    "consultar tours, destinos y experiencias publicados. No inventes precios, fechas ni "
    "disponibilidad: si el CMS no lo indica, dilo."
)


class CatalogModule:
    name = "catalog"
    description = "Tours, destinos y experiencias: búsqueda y detalle de la oferta publicada."

    def build_graph(self, ctx: ModuleContext) -> CompiledStateGraph:
        repo = PayloadCatalogRepository(ctx.settings)
        return create_agent(
            ctx.llm,
            tools=build_tools(repo, site=ctx.settings.default_site),
            system_prompt=SYSTEM_PROMPT,
            name=self.name,
        )
