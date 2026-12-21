from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from illapa_agent.shared.config import Settings


def build_chat_model(settings: Settings) -> BaseChatModel:
    """Único punto donde se instancia el LLM; los módulos lo reciben inyectado."""
    if settings.llm_temperature is None:
        return init_chat_model(settings.llm_model)
    return init_chat_model(settings.llm_model, temperature=settings.llm_temperature)
