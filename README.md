# RAG Playground

Interactive RAG playground. See [docs/DESIGN.md](docs/DESIGN.md) for design decisions
and [planning/tickets/](planning/tickets/) for the build breakdown.

Monorepo:

- `frontend/` — Vite + React 19 (React Compiler) + Tailwind + TanStack Router/Query SPA
- `backend/` — FastAPI + Pydantic + Uvicorn API
- `docker-compose.yml` — single-entry-point stack (Caddy serves the SPA and proxies `/api/*`)

## Prerequisites

- Node 24 (`nvm use 24`) and [bun](https://bun.sh) 1.4+
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Docker (for the composed stack)

## Run the whole stack (Docker)

```
docker compose up --build
```

Open http://localhost:8080 — the SPA fetches `/api/health` through the typed client
and renders the backend message.

## Local development

Backend:

```
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

Frontend (separate terminal):

```
cd frontend
bun install
bun run dev
```

The Vite dev server proxies `/api/*` to the backend on port 8000.

## Regenerate the typed API client

With the backend running on port 8000:

```
cd frontend
bun run gen:api
```

This reads FastAPI's OpenAPI schema and regenerates `src/api/schema.d.ts`.

## Tracing (Phoenix)

`docker compose up` also starts [Phoenix](https://github.com/Arize-ai/phoenix). Open **http://localhost:6006**
(bound to localhost only: traces contain user queries) and pick the `rag-playground` project.

Each `/api/ask` produces one trace named `rag.query` with child spans `query.translate`, `retrieval`
(embed/search timings, raw hit count) and `generation` (provider, model, time to first token, answer length).
To find a query's trace, open the project's Traces tab and match the `input.value` (the query) or the timestamp;
the span attributes carry `rag.k`, `rag.multi_query`, `llm.provider`, `llm.model`. The API key is never recorded.

Phoenix is pinned to a specific image version and runs with auth disabled (it is bound to localhost; enable
`PHOENIX_ENABLE_AUTH` and configure it yourself before exposing it). Phoenix stores user queries in its volume.

Tracing is best-effort: it is on only when `PHOENIX_COLLECTOR_ENDPOINT` is set (compose sets it), and if Phoenix
is down queries are still served (exports fail quietly in the background). For local dev without Docker, run
`phoenix serve` and export `PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006` before starting the backend.

## Session lifetime (TTL)

Sessions are anonymous and ephemeral. Each request refreshes a session's activity marker and its cookie, and a
background sweep (on startup, then every `SESSION_SWEEP_MINUTES`, default 15) deletes sessions idle for longer than
`SESSION_TTL_HOURS` (default 24): their uploaded files, runs and Chroma collection. Other sessions are untouched.
Orphans (a collection with no session directory) are removed too. Set `SESSION_SWEEP_MINUTES=0` to disable the sweep.

## End-to-end test (Playwright + fake LLM)

One full-stack journey (upload PDF, chunk preview, embed, ask, score, compare) runs in a real browser against
the real Compose stack. Embeddings and Chroma are real; only the LLM is replaced by `e2e/fake-llm`, a tiny
deterministic OpenAI-compatible server.

```bash
docker compose -f docker-compose.yml -f docker-compose.e2e.yml up --build -d --wait backend web fake-llm
cd e2e && bun install && bunx playwright install chromium && bunx playwright test
docker compose -f docker-compose.yml -f docker-compose.e2e.yml down -v
```

The first run downloads the embedding model into the backend container, so it needs network and takes a minute.
`docker-compose.e2e.yml` sets `ALLOW_PRIVATE_LLM_HOSTS=1` so the backend may call the fake LLM on the private
network. CI (`.github/workflows/e2e.yml`) does the same on every push and PR. Add edge cases (caps, bad key,
empty retrieval) as extra specs under `e2e/tests/`.

## Tests

```
cd backend && uv run pytest
cd frontend && bun run test
cd frontend && bun run typecheck
```

## Conventions

- Effect is used only as a plain library inside query/fetch functions (typed errors,
  retries, streaming) — never built or run during React render.
