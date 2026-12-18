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
│   ├── editorial/        # Corrige y mejora (SEO) los textos de las páginas del CMS
│   └── knowledge/        # Cultura andina / artículos (base para RAG)
│       ├── module.py         # Implementa AgentModule; arma el subgrafo (create_agent)
│       ├── infrastructure/   # Adaptadores: CMS, vector store, APIs externas
│       ├── application/      # Herramientas (tools) y casos de uso
│       └── domain/           # Modelos y puertos (Protocol)
├── persistence/          # PostgreSQL: checkpoints y dueño de cada conversación
└── shared/               # Núcleo compartido: config, LLM, estado, contexto, logging, contrato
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

## Editor de contenidos (`editorial`)

El equipo de ventas y marketing escribe los textos en el CMS; el agente los corrige (ortografía, gramática, claridad) y los mejora para SEO sin inventar datos ni quitar la experiencia del autor. El prompt está fijo en `modules/editorial/application/prompt.py`.

Herramientas, sobre la colección `pages` de Payload:

- `search_pages`: busca páginas por título.
- `read_page_texts`: lista los textos editables de una página (incluido su borrador) con su ruta, su nombre y su límite de caracteres. Son solo campos de prosa: títulos, textos, preguntas y respuestas, botones, SEO, resumen y el texto enriquecido. Enlaces, rutas, slugs, nombres de personas, cifras e ids no se tocan. El resumen y el título y la descripción SEO se listan siempre, aunque estén vacíos, para que el agente pueda redactarlos.
- `update_page_texts`: guarda los textos aprobados **como borrador** (`?draft=true`); lo publicado no cambia hasta que una persona lo publique en el CMS. Cada cambio lleva el texto que el agente leyó: si alguien lo cambió entretanto, se rechaza en vez de pisarlo. Respeta los límites del CMS (título SEO 70, descripción SEO 170, resumen 300).

El agente actúa **con la sesión del editor**: el token de sesión del CMS llega en el contexto de cada llamada y el CMS aplica sus permisos (un editor solo ve y edita las páginas de sus sitios). El token no se guarda en los checkpoints.

```python
from illapa_agent.shared.context import AgentContext

await graph.ainvoke(
    {"messages": [...]},
    await persistence.config_for(thread_id, user_id),
    context=AgentContext(cms_token=token_del_editor, user_id=user_id),
)
```

En local, `ILLAPA_CMS_TOKEN=<token de POST /api/users/login> uv run illapa-agent`.

## Persistencia

Las conversaciones se guardan en **PostgreSQL 17**, el mismo servidor que usa el CMS (`Pagina-Illapa`), pero en una **base propia** (`illapa_agent`) con su propio rol, como hace la API de la plataforma: el agente no lee ni escribe la base del CMS.

- **Checkpoints** (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`): estado de cada conversación, del checkpointer `AsyncPostgresSaver` de LangGraph.
- **`agent_threads`**: `thread_id` (uuid) de cada conversación, `user_id` (el `users.id` del editor en el CMS) y `created_at`. No hay clave foránea porque el usuario vive en otra base.

```bash
DB_AGENT_PASSWORD=... psql -h <host> -U postgres -d postgres -f infrastructure/database/roles.sql
uv run illapa-agent-migrate   # crea o actualiza el esquema; idempotente
```

```python
from illapa_agent.persistence import ConversationNotFound, open_persistence

async with open_persistence(settings) as persistence:
    graph = build_orchestrator(ctx, modules, checkpointer=persistence.checkpointer)
    thread = await persistence.start_conversation(user_id=editor_id)
    config = await persistence.config_for(thread.thread_id, editor_id)  # valida el dueño
    await graph.ainvoke({"messages": [...]}, config)
    await persistence.threads.list_for_user(editor_id)
    await persistence.delete_conversation(thread.thread_id, editor_id)  # y sus checkpoints
```

`config_for` y `delete_conversation` lanzan `ConversationNotFound` si la conversación no existe o es de otro usuario.

Las pruebas de integración usan un PostgreSQL real; crean y borran una base por prueba:

```bash
ILLAPA_TEST_DATABASE_URL=postgresql://postgres@localhost:5432/postgres uv run pytest
```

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
- `editorial`: aprobación de cambios con interrupción de LangGraph (hoy la pide el prompt; el resultado siempre queda como borrador), y el prompt editable desde el CMS.
- `editorial`: el texto enriquecido se edita por fragmentos (cada tramo con su formato); una frase con negrita en medio son varios campos.
