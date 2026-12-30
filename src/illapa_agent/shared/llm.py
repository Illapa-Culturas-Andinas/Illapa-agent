from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from illapa_agent.shared.config import Settings

# Una sugerencia es una frase: basta el modelo pequeño del mismo proveedor, mucho más barato.
_SMALL_MODELS = {
    "openai": "openai:gpt-6-luna",
    "anthropic": "anthropic:claude-haiku-5-5",
}


def _build(model: str, temperature: float | None) -> BaseChatModel:
    if temperature is None:
        return init_chat_model(model)
    return init_chat_model(model, temperature=temperature)


def build_chat_model(settings: Settings) -> BaseChatModel:
    """Único punto donde se instancia el LLM; los módulos lo reciben inyectado."""
    return _build(settings.llm_model, settings.llm_temperature)


def build_suggestion_model(settings: Settings) -> BaseChatModel:
    """Modelo del autocompletado: el configurado, el pequeño del proveedor o el del chat."""
    provider = settings.llm_model.partition(":")[0]
    model = settings.suggestion_model or _SMALL_MODELS.get(provider)
    return _build(model, None) if model else build_chat_model(settings)


def failure_code(error: BaseException) -> str:
    """Por qué falló el proveedor del modelo, para que el panel lo explique.

    Los clientes de OpenAI y Anthropic comparten `status_code`; el saldo agotado llega como 429
    `insufficient_quota` (OpenAI) o como 400 «credit balance is too low» (Anthropic).
    """
    current: BaseException | None = error
    while current is not None:
        status = getattr(current, "status_code", None)
        if isinstance(status, int):
            detail = f"{getattr(current, 'code', '')} {current}".lower()
            if "insufficient_quota" in detail or "credit balance" in detail or status == 402:
                return "model_credit"
            if status in (401, 403):
                return "model_key"
            if status == 429 or status >= 500:
                return "model_busy"
        current = current.__cause__ or current.__context__
    return "agent_failed"
