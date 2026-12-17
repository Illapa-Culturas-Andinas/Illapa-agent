from typing import Annotated, NotRequired

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class AgentState(TypedDict):
    """Estado común que fluye entre el orquestador y los subgrafos de módulo."""

    messages: Annotated[list[AnyMessage], add_messages]
    route: NotRequired[str]
    site: NotRequired[str | None]
