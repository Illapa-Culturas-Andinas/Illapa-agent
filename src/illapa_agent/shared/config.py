from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración leída de variables ILLAPA_* o de `.env`."""

    model_config = SettingsConfigDict(env_prefix="ILLAPA_", env_file=".env", extra="ignore")

    env: str = "local"
    log_level: str = "INFO"

    # Modelo en formato `proveedor:modelo` (langchain.chat_models.init_chat_model).
    llm_model: str = "anthropic:claude-sonnet-5-5"
    # Sin valor (o `none`) no se envía: los modelos actuales de Anthropic y los de razonamiento
    # de OpenAI rechazan la petición si llega.
    llm_temperature: float | None = None

    # Autocompletado de los campos: vacío usa el modelo del chat; aquí conviene uno rápido.
    suggestion_model: str | None = None
    suggestion_timeout_seconds: float = 30.0
    # SEO de una página entera, con el modelo del chat.
    seo_timeout_seconds: float = 90.0

    # Payload CMS (apps/cms). Puerto local 3001.
    cms_base_url: str = "http://localhost:3001"
    cms_api_key: SecretStr | None = None
    cms_timeout_seconds: float = 10.0
    default_site: str | None = Field(default=None, description="Sitio por mercado (en, es, pt)")

    # Persistencia: base propia del agente en el mismo servidor PostgreSQL 17 que el CMS
    # (p. ej. postgresql://illapa_agent:<clave>@postgres:5432/illapa_agent).
    database_url: SecretStr | None = None
    database_pool_min_size: int = 1
    database_pool_max_size: int = 10

    # API HTTP que usa el chat del CMS (`uv run illapa-agent-serve`).
    http_host: str = "127.0.0.1"
    http_port: int = 8100

    @field_validator("llm_temperature", mode="before")
    @classmethod
    def _temperatura_sin_valor(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() in {"", "none"}:
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
