import asyncio
import os
import uuid

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from illapa_agent.shared.context import AgentContext


async def _repl() -> None:
    from illapa_agent.bootstrap import create_app

    app = create_app(checkpointer=InMemorySaver())
    config: RunnableConfig = {"configurable": {"thread_id": str(uuid.uuid4())}}
    # Sesión del editor en el CMS para probar la edición en local (token de /api/users/login).
    context = AgentContext(cms_token=os.environ.get("ILLAPA_CMS_TOKEN") or None)
    print("Illapa Agent — escribe 'salir' para terminar.")
    while True:
        try:
            text = (await asyncio.to_thread(input, "> ")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"salir", "exit", "quit"}:
            break
        if not text:
            continue
        result = await app.ainvoke({"messages": [HumanMessage(text)]}, config, context=context)
        print(f"[{result.get('route')}] {result['messages'][-1].content}")


def main() -> None:
    """REPL local: `uv run illapa-agent`."""
    asyncio.run(_repl())
