import uuid

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver


def main() -> None:
    """REPL local: `uv run illapa-agent`."""
    from illapa_agent.bootstrap import create_app

    app = create_app(checkpointer=InMemorySaver())
    config: RunnableConfig = {"configurable": {"thread_id": str(uuid.uuid4())}}
    print("Illapa Agent — escribe 'salir' para terminar.")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"salir", "exit", "quit"}:
            break
        if not text:
            continue
        result = app.invoke({"messages": [HumanMessage(text)]}, config)
        print(f"[{result.get('route')}] {result['messages'][-1].content}")
