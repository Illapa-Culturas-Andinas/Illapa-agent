"""Export para `langgraph dev` / LangGraph Platform (ver langgraph.json).

La plataforma aporta su propio checkpointer, por eso no se pasa uno aquí.
"""

from illapa_agent.bootstrap import create_app

graph = create_app()
