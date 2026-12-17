from typing import Literal

from pydantic import BaseModel

CatalogKind = Literal["tours", "destinations", "experiences"]


class CatalogItem(BaseModel):
    id: str
    kind: CatalogKind
    title: str
    summary: str
    slug: str | None = None
