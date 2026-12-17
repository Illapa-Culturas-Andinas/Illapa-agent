from illapa_agent.modules.knowledge.domain.models import KnowledgeSnippet


class InMemoryKnowledgeRetriever:
    """Retriever provisional por coincidencia de palabras.

    Sustituir por un adaptador de vector store (p. ej. pgvector sobre `articles`)
    que implemente el mismo puerto `KnowledgeRetriever`.
    """

    def __init__(self, snippets: list[KnowledgeSnippet] | None = None) -> None:
        self._snippets = snippets or []

    def retrieve(self, query: str, *, limit: int = 4) -> list[KnowledgeSnippet]:
        terms = {t for t in query.lower().split() if len(t) > 2}
        scored = [
            (sum(t in f"{s.title} {s.content}".lower() for t in terms), s) for s in self._snippets
        ]
        return [s for score, s in sorted(scored, key=lambda x: -x[0]) if score > 0][:limit]
