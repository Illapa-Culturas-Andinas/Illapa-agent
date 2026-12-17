from pydantic import BaseModel


class KnowledgeSnippet(BaseModel):
    source: str
    title: str
    content: str
