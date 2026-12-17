from typing import Protocol

from illapa_agent.modules.knowledge.domain.models import KnowledgeSnippet


class KnowledgeRetriever(Protocol):
    def retrieve(self, query: str, *, limit: int = 4) -> list[KnowledgeSnippet]: ...
