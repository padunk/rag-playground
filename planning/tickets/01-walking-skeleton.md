# 01: Walking skeleton

**What to build:** A monorepo that stands up end-to-end on `docker-compose up`: the React SPA loads in the browser, calls a "hello" endpoint on the FastAPI backend through a generated, typed client, and renders the response. This is the walking skeleton every later slice hangs off — no RAG behaviour yet, just a complete thin path from browser to Python and back.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Monorepo layout: `frontend/` (Vite SPA), `backend/` (FastAPI), root `docker-compose.yml`, `docs/` (D17).
- [ ] Backend: FastAPI + Pydantic + Uvicorn (D11) with a trivial health/hello endpoint and auto-generated OpenAPI.
- [ ] Frontend: Vite + React 19 with React Compiler 1.0 via `@vitejs/plugin-react` 6+ (compiler preset runs first in the Babel pipeline), Tailwind CSS, TanStack Router, TanStack Query (D3, D10).
- [ ] Typed API client generated from FastAPI's OpenAPI via `openapi-typescript`, consumed by TanStack Query (D20); regeneration is a documented, repeatable command.
- [ ] `docker-compose up` brings up backend + static SPA behind one entry point; the SPA fetches the hello endpoint through the typed client and renders it.
- [ ] Effect is wired as a plain library usable inside `queryFn`, with the guardrail documented: no Effect built/run during render (D10 caveat, D19).
- [ ] pytest and Vitest/RTL harnesses run green with a smoke test on each side (D21).
