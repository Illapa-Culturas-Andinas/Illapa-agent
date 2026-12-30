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
    """Módulos del chat del CMS: solo el editor de contenidos.

    `catalog` y `knowledge` son para un asistente de viajeros que aún no existe: el CMS no tiene
    las colecciones que `catalog` consulta y `knowledge` no tiene artículos cargados.
    """
    return [EditorialModule()]


def create_app(
    checkpointer: BaseCheckpointSaver | None = None, settings: Settings | None = None
) -> CompiledStateGraph[Any, Any, Any, Any]:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    ctx = ModuleContext(settings=settings, llm=build_chat_model(settings))
    return build_orchestrator(ctx, registered_modules(), checkpointer=checkpointer)
