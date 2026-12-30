"""Módulo editorial: lee los textos de las páginas del CMS, los corrige y mejora para SEO y
guarda los cambios aprobados como borrador.

API pública del módulo: `EditorialModule` y `DRAFT_SAVED_PREFIX` (inicio de la respuesta
de las herramientas cuando guardan un borrador), y `suggest` con su `SuggestionRequest` (texto
para un campo). El resto es interno.
"""

from illapa_agent.modules.editorial.application.suggest import SuggestionRequest, suggest
from illapa_agent.modules.editorial.application.tools import SAVED as DRAFT_SAVED_PREFIX
from illapa_agent.modules.editorial.module import EditorialModule

__all__ = ["DRAFT_SAVED_PREFIX", "EditorialModule", "SuggestionRequest", "suggest"]
