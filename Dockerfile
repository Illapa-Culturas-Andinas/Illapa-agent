# Imagen del agente: la API HTTP (`illapa-agent-serve`) que usa la plataforma (ASSISTANT_URL).
#   docker build -t illapa-agent .
# Configuración por variables ILLAPA_* (README) y la clave del proveedor del modelo (ANTHROPIC_API_KEY u OPENAI_API_KEY).
# Antes del primer arranque y tras cada actualización: `illapa-agent-migrate` con la misma imagen.
FROM ghcr.io/astral-sh/uv:0.9.29-python3.12-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin agent
WORKDIR /app
COPY --from=build /app /app
# Escucha en todas las interfaces del contenedor: el puerto no se publica, solo lo alcanza la API.
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 ILLAPA_ENV=production ILLAPA_HTTP_HOST=0.0.0.0
USER agent
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/v1/health', timeout=4)"]
CMD ["illapa-agent-serve"]
