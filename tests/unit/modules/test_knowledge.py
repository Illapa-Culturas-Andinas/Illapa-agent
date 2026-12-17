from illapa_agent.modules.knowledge.domain.models import KnowledgeSnippet
from illapa_agent.modules.knowledge.infrastructure.in_memory_retriever import (
    InMemoryKnowledgeRetriever,
)


def test_retriever_ranks_by_term_overlap() -> None:
    retriever = InMemoryKnowledgeRetriever(
        [
            KnowledgeSnippet(source="a", title="Inti Raymi", content="fiesta del sol en Cusco"),
            KnowledgeSnippet(source="b", title="Pachamama", content="ofrenda a la tierra"),
        ]
    )
    [hit] = retriever.retrieve("fiesta del sol")
    assert hit.title == "Inti Raymi"
