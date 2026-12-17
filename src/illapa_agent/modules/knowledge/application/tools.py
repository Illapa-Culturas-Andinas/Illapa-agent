from langchain_core.tools import BaseTool, tool

from illapa_agent.modules.knowledge.domain.ports import KnowledgeRetriever


def build_tools(retriever: KnowledgeRetriever) -> list[BaseTool]:
    @tool
    def search_knowledge(query: str) -> str:
        """Recupera fragmentos de artículos sobre cultura, historia y tradiciones andinas."""
        snippets = retriever.retrieve(query)
        if not snippets:
            return "No hay fragmentos relevantes en la base de conocimiento."
        return "\n\n".join(f"### {s.title} ({s.source})\n{s.content}" for s in snippets)

    return [search_knowledge]
