"""Composition root: el único lugar que conoce los módulos concretos y arma la aplicación."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from illapa_agent.modules.editorial import EditorialModule
from illapa_agent.orchestrator import build_orchestrator
from illapa_agent.shared.config import Settings, get_settings
from illapa_agent.shared.llm import build_chat_model
from illapa_agent.shared.logging import configure_logging
from illapa_agent.shared.module import AgentModule, ModuleContext


def registered_modules() -> list[AgentModule]:
    """Módulos a los que el router puede enviar una consulta.

    `catalog` y `knowledge` no se registran: las colecciones que consulta el primero no existen
    en el CMS y el segundo no tiene contenido. Se añaden aquí cuando tengan datos reales.
    """
    return [EditorialModule()]


def create_app(
    checkpointer: BaseCheckpointSaver | None = None, settings: Settings | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    ctx = ModuleContext(settings=settings, llm=build_chat_model(settings))
    return build_orchestrator(ctx, registered_modules(), checkpointer=checkpointer)
