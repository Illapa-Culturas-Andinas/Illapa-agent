from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ToolErrorMiddleware
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.modules.editorial.application.editor import PageEditor
from illapa_agent.modules.editorial.application.prompt import SYSTEM_PROMPT
from illapa_agent.modules.editorial.application.tools import build_tools, tool_failed
from illapa_agent.modules.editorial.domain.ports import PagesRepository
from illapa_agent.modules.editorial.infrastructure.payload_pages import PayloadPagesRepository
from illapa_agent.shared.context import AgentContext
from illapa_agent.shared.module import ModuleContext


class EditorialModule:
    name = "editorial"
    description = (
        "Edición de contenidos del CMS: leer los textos de una página, corregir ortografía y "
        "redacción, mejorarlos para SEO, crear páginas nuevas y llevar o traducir una página a "
        "otro sitio o idioma. Todo se guarda como borrador."
    )

    def __init__(self, repo: PagesRepository | None = None) -> None:
        self._repo = repo

    def build_graph(self, ctx: ModuleContext) -> CompiledStateGraph[Any, Any, Any, Any]:
        repo = self._repo or PayloadPagesRepository(ctx.settings)
        return create_agent(
            ctx.llm,
            tools=build_tools(PageEditor(repo)),
            system_prompt=SYSTEM_PROMPT,
            middleware=[ToolErrorMiddleware(tool_failed)],
            context_schema=AgentContext,
            name=self.name,
        )
