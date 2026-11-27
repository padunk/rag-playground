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

## Tests

```
cd backend && uv run pytest
cd frontend && bun run test
cd frontend && bun run typecheck
```

## Conventions

- Effect is used only as a plain library inside query/fetch functions (typed errors,
  retries, streaming) — never built or run during React render.
