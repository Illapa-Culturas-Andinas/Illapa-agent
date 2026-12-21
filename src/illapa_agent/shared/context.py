from dataclasses import dataclass, field


@dataclass(frozen=True)
class AgentContext:
    """Datos de la petición en curso que no forman parte de la conversación.

    Se pasan con `graph.ainvoke(..., context=AgentContext(...))` y llegan a nodos y
    herramientas por el `runtime`. LangGraph no los guarda en los checkpoints: la sesión del
    editor no queda en la base del agente.
    """

    # Token de sesión del editor en el CMS (Payload: cabecera `Authorization: JWT <token>`).
    # El agente actúa con sus permisos: solo ve y edita las páginas de sus sitios.
    cms_token: str | None = field(default=None, repr=False)
    # `users.id` del editor en el CMS (el mismo `user_id` de `agent_threads`).
    user_id: int | None = None
