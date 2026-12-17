"""Módulos de negocio. Cada uno es independiente: no importa a otro módulo.

Estructura interna (capas, de arriba abajo):
  module.py        -> implementación de AgentModule (wiring del subgrafo)
  infrastructure/  -> adaptadores (CMS, vector store, APIs)
  application/     -> herramientas y casos de uso; depende de puertos de domain
  domain/          -> modelos y puertos (Protocol); sin dependencias externas
"""
