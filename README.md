# illapa-agent

Agente conversacional de Illapa Culturas Andinas con **LangGraph** y **LangChain**, organizado como **monolito modular**: un solo despliegue, con módulos de negocio aislados que se comunican únicamente a través del contrato `AgentModule`.

## Arquitectura

```
src/illapa_agent/
├── entrypoints/          # Puntos de entrada: CLI (REPL) y export para `langgraph dev`
├── bootstrap.py          # Composition root: registra módulos e inyecta dependencias
├── orchestrator/         # Grafo raíz: router → subgrafo del módulo → END
├── modules/              # Módulos de negocio, independientes entre sí
│   ├── catalog/          # Tours, destinos y experiencias (Payload CMS)
│   └── knowledge/        # Cultura andina / artículos (base para RAG)
│       ├── module.py         # Implementa AgentModule; arma el subgrafo (create_agent)
│       ├── infrastructure/   # Adaptadores: CMS, vector store, APIs externas
│       ├── application/      # Herramientas (tools) y casos de uso
│       └── domain/           # Modelos y puertos (Protocol)
└── shared/               # Núcleo compartido: config, LLM, estado, logging, contrato
```

Flujo: el `Router` clasifica el último mensaje (salida estructurada) y deriva al subgrafo del módulo, o al nodo `general` si ninguno aplica. Cada módulo es un agente ReAct (`langchain.agents.create_agent`) con sus propias herramientas.

### Reglas de dependencia

Verificadas con [import-linter](https://import-linter.readthedocs.io/) (`uv run lint-imports`):

1. Capas: `entrypoints → bootstrap → orchestrator | modules → shared`.
2. Los módulos no se importan entre sí.
3. Dentro de cada módulo: `module → infrastructure → application → domain`.

El orquestador nunca importa módulos concretos; solo `bootstrap.py` los conoce.

### Añadir un módulo

1. Copiar la estructura de `modules/knowledge/` como `modules/<nombre>/`.
2. Exponer en su `__init__.py` una clase con `name`, `description` y `build_graph(ctx)`.
3. Registrarla en `bootstrap.registered_modules()`.
4. Añadirla a los contratos `independence` y `layers` de `pyproject.toml`.

## Uso

```bash
uv sync
cp .env.example .env          # completar ANTHROPIC_API_KEY y datos del CMS

uv run illapa-agent           # REPL local con memoria en proceso
uv run langgraph dev          # LangGraph Studio + API local (langgraph.json)
```

El modelo se configura con `ILLAPA_LLM_MODEL` en formato `proveedor:modelo` (`init_chat_model`). Para otro proveedor, añadir su integración (`uv add langchain-<proveedor>`).

## Calidad

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run lint-imports
```

## Pendiente

- `knowledge`: sustituir `InMemoryKnowledgeRetriever` por un retriever real (p. ej. pgvector sobre `articles`).
- `catalog`: confirmar con el equipo del CMS el filtro por sitio (`where[site][equals]`) y la autenticación por API key de solo lectura.
- Checkpointer persistente (Postgres) para despliegues fuera de LangGraph Platform.
