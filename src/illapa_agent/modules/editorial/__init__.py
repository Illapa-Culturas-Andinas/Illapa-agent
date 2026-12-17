"""Módulo editorial: lee los textos de las páginas del CMS, los corrige y mejora para SEO y
guarda los cambios aprobados como borrador.

API pública del módulo: solo `EditorialModule`. El resto es interno.
"""

from illapa_agent.modules.editorial.module import EditorialModule

__all__ = ["EditorialModule"]
