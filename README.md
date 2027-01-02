# illapa-agent

Agente conversacional de Illapa Culturas Andinas con **LangGraph** y **LangChain**, organizado como **monolito modular**: un solo despliegue, con módulos de negocio aislados que se comunican únicamente a través del contrato `AgentModule`.

## Arquitectura

```
src/illapa_agent/
├── entrypoints/          # Puntos de entrada: CLI (REPL) y export para `langgraph dev`
├── bootstrap.py          # Composition root: registra módulos e inyecta dependencias
├── orchestrator/         # Grafo raíz: router → subgrafo del módulo → END
├── modules/              # Módulos de negocio, independientes entre sí
│   ├── catalog/          # Tours, destinos y experiencias (sin registrar)
│   ├── editorial/        # Corrige y mejora (SEO) los textos de las páginas del CMS
│   └── knowledge/        # Cultura andina / artículos (sin registrar)
│       ├── module.py         # Implementa AgentModule; arma el subgrafo (create_agent)
│       ├── infrastructure/   # Adaptadores: CMS, vector store, APIs externas
│       ├── application/      # Herramientas (tools) y casos de uso
│       └── domain/           # Modelos y puertos (Protocol)
├── persistence/          # PostgreSQL: checkpoints y dueño de cada conversación
└── shared/               # Núcleo compartido: config, LLM, estado, contexto, logging, contrato
```

El chat del CMS registra solo `editorial`, que atiende todos los mensajes sin enrutador. `catalog` y `knowledge` quedan para un asistente de viajeros: sus fuentes todavía no existen en el CMS.

Flujo con varios módulos: el `Router` clasifica el último mensaje (salida estructurada) y deriva al subgrafo del módulo, o al nodo `general` si ninguno aplica. Cada módulo es un agente ReAct (`langchain.agents.create_agent`) con sus propias herramientas.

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
cp .env.example .env          # completar la clave del proveedor del modelo y datos del CMS

uv run illapa-agent           # REPL local con memoria en proceso
uv run langgraph dev          # LangGraph Studio + API local (langgraph.json)
```

El modelo se configura con `ILLAPA_LLM_MODEL` en formato `proveedor:modelo` (`init_chat_model`), con la clave de su proveedor: `ANTHROPIC_API_KEY` o `OPENAI_API_KEY` (las integraciones de Anthropic y OpenAI vienen instaladas). `ILLAPA_LLM_TEMPERATURE` fija la temperatura; sin ella (o con `none`) no se envía, como necesitan los modelos actuales de Anthropic y los de razonamiento de OpenAI. `ILLAPA_SUGGESTION_MODEL` elige el modelo del autocompletado de los campos; vacío, usa el pequeño del mismo proveedor (`openai:gpt-6-luna` o `anthropic:claude-haiku-5-5`) y, con otro proveedor, el del chat. Para otro proveedor, añadir su integración (`uv add langchain-<proveedor>`).

## Editor de contenidos (`editorial`)

El equipo de ventas y marketing escribe los textos en el CMS; el agente los corrige (ortografía, gramática, claridad) y los mejora para SEO sin inventar datos ni quitar la experiencia del autor. El prompt está fijo en `modules/editorial/application/prompt.py`.

Herramientas, sobre la colección `pages` de Payload. Los campos salen del esquema que publica el CMS (`GET /api/assistant/schema`, derivado de su configuración), así que el agente ve todo lo que hay, también lo vacío, sin copiar la definición del CMS:

- `search_pages`: busca, lista o cuenta páginas por título, sitio y plantilla (el tipo de página).
- `read_page_texts`: lee una página (incluido su borrador) y devuelve:
  - todos sus textos de prosa con su ruta, su nombre y su límite de caracteres, **también los vacíos** de cualquier componente (la respuesta de una pregunta frecuente, la descripción de un día, el SEO, el resumen...). Son solo campos de prosa: títulos, textos, preguntas y respuestas, botones, SEO, resumen y texto enriquecido. Enlaces, rutas, slugs, nombres de personas, cifras, altitudes e ids no se tocan;
  - las listas a las que se pueden agregar filas (preguntas frecuentes, días de itinerario, elementos de una lista, incluye / no incluye...) con sus campos y cuántas filas admiten;
  - si la página **no** usa plantilla, los componentes que se pueden agregar. Con plantilla, los componentes los fija la plantilla y solo se completan.
- `update_page_texts`: guarda textos corregidos, mejorados o redactados (también en campos vacíos).
- `add_page_items`: agrega filas al final de una lista (una pregunta frecuente, un día de itinerario...).
- `add_page_component`: agrega un componente al final de una página sin plantilla. Solo se ofrecen los que tienen sentido con texto (texto, lista, itinerario, incluye / no incluye, preguntas frecuentes, tabla); los que dependen de imágenes, enlaces, cifras o coordenadas (portada, galería, imagen, vídeo, mapa, datos del tour) no.

- `list_creation_options`: sitios del editor con su idioma, sus categorías y las plantillas (`GET /api/assistant/options`).
- `create_page`: crea una página como borrador, con los componentes de su plantilla vacíos.

Cada sitio es un mercado: el agente escribe su SEO en su idioma, para cómo busca ese público, y no traduce páginas. La de otro mercado le sirve solo como fuente de datos.

Todo se guarda **como borrador** (`?draft=true`): lo publicado no cambia hasta que una persona lo publique en el CMS. Cada cambio de texto lleva el texto que el agente leyó: si alguien lo cambió entretanto, se rechaza en vez de pisarlo. Las escrituras sobre una misma página van de una en una (el modelo puede pedir varias herramientas a la vez). Se respetan los límites del CMS (longitud, filas máximas, campos obligatorios); las filas y componentes nuevos solo se crean si todos sus campos obligatorios son texto.

El agente actúa **con la sesión del editor**: el token de sesión del CMS llega en el contexto de cada llamada y el CMS aplica sus permisos (un editor solo ve y edita las páginas de sus sitios). El token no se guarda en los checkpoints.

Si una herramienta falla (el CMS no responde, da un error 500...), el agente recibe el fallo como respuesta y se lo explica al editor: la conversación conserva lo que ya se guardó en ese turno.

```python
from illapa_agent.shared.context import AgentContext

await graph.ainvoke(
    {"messages": [...]},
    await persistence.config_for(thread_id, user_id),
    context=AgentContext(cms_token=token_del_editor, user_id=user_id),
)
```

En local, `ILLAPA_CMS_TOKEN=<token de POST /api/users/login> uv run illapa-agent`.

## Chat en el panel del CMS (API HTTP)

Vendedores y marketeros usan el agente desde el CMS: la barra lateral del panel, que sabe qué página está abierta, y las sugerencias de cada campo. El navegador habla con la API de la plataforma (NestJS), que comprueba quién es, deja constancia y reenvía la petición al agente con un permiso de minutos del CMS.

```bash
uv run illapa-agent-serve     # API en ILLAPA_HTTP_HOST:ILLAPA_HTTP_PORT (127.0.0.1:8100)
```

En el CMS, `ASSISTANT_URL=http://<host del agente>:8100` (sin la variable, el chat aparece desactivado). Requiere `ILLAPA_DATABASE_URL` y `ILLAPA_CMS_BASE_URL`.

| Método y ruta | Qué hace |
|---|---|
| `GET /v1/health` | Estado. |
| `GET /v1/conversations` | Conversaciones del editor (las 30 últimas, con su primer mensaje). |
| `POST /v1/conversations` | Nueva conversación (201). |
| `GET /v1/conversations/{id}/messages` | Mensajes visibles (los del editor y las respuestas; no las herramientas). |
| `POST /v1/conversations/{id}/messages` | `{"text": "...", "pageId": 9}` → respuesta del agente y `saved` (si guardó un borrador). |
| `POST /v1/suggestions` | Texto para un campo mientras se llena: `{"mode": "complete\|write\|improve", "label", "language", "text", "maxLength", "context"}` → `{"text"}`. No guarda nada. |

`POST /v1/seo` propone de una vez el SEO de una página, con el modelo del chat: `{"language", "panelLanguage", "keyword", "notes", "faq", "context"}` → `{"keyword", "title", "description", "excerpt", "faq": [{"question", "answer"}], "missing": ["…"]}`. `missing` son las preguntas para guías y ventas: lo que la página necesita y nadie ha escrito. No guarda nada.

Cada petición lleva `Authorization: JWT <token del CMS>`; el agente la valida con `GET /api/users/me` del CMS y usa ese id de usuario: cada editor solo ve sus conversaciones (otra devuelve 404). Errores: 401 sin sesión válida, 409 si la conversación ya está respondiendo, 502 si falló el modelo (`model_credit` sin saldo, `model_key` clave rechazada, `model_busy` saturado, `agent_failed` el resto), 503 si el CMS no responde. La API escucha en `127.0.0.1` por defecto: no la exponga a internet, solo al servidor del CMS.

### Imagen Docker

```bash
docker build -t illapa-agent .
docker run --rm -e ILLAPA_DATABASE_URL=... illapa-agent illapa-agent-migrate   # antes del primer arranque y tras actualizar
docker run -d -e ILLAPA_DATABASE_URL=... -e ILLAPA_CMS_BASE_URL=http://cms:3001 -e ANTHROPIC_API_KEY=... illapa-agent   # o OPENAI_API_KEY
```

Cada cambio en `main` publica su imagen en `ghcr.io/illapa-culturas-andinas/illapa-agent` (`.github/workflows/imagen.yml`). La plataforma despliega la que fija `infrastructure/release/asistente.env` en Pagina-Illapa.

Corre con un usuario sin privilegios, escucha en el puerto 8100 del contenedor (no lo publique) y declara su comprobación de salud (`/v1/health`).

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

- `knowledge`: sustituir `InMemoryKnowledgeRetriever` por un retriever real (p. ej. pgvector sobre los artículos) y registrarlo en `bootstrap.py`.
- `catalog`: el CMS no tiene las colecciones `tours`, `destinations` ni `experiences`; consultar `pages` con la sesión del editor y registrarlo en `bootstrap.py`.
- `editorial`: quitar filas o componentes, y mover filas (hoy solo se agregan al final).
- Chat: respuestas en streaming (hoy el CMS espera la respuesta completa, hasta 5 minutos).
- `editorial`: aprobación de cambios con interrupción de LangGraph (hoy la pide el prompt; el resultado siempre queda como borrador), y el prompt editable desde el CMS.
- `editorial`: el texto enriquecido se edita por fragmentos (cada tramo con su formato); una frase con negrita en medio son varios campos.
