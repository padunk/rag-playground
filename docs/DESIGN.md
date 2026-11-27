# RAG Playground — Design Decisions

> A living document built during design grilling. Captures *what we decided* and
> *why*, so the reasoning survives into implementation. Updated each round.

Last updated: 2026-11-24

## 1. What this is

An interactive **RAG playground**: a teaching/experimentation tool where a user
uploads files, brings their own LLM (via API key), and tunes every stage of a
RAG pipeline (chunking, query translation, routing, indexing, retrieval,
generation) while observing output quality.

Reference mental model: the "Query Translation" RAG map — query construction,
query translation, routing, indexing, retrieval, generation.

## 2. Settled decisions

### D1 — Deployment: local for dev, **hosted/shared as the goal**
- Dev runs fully local (keys in `.env`, Chroma as a local persistent dir).
- The product goal is a **shared, hosted app** others can use.
- **Consequence:** we must design for multi-user from the start — key custody,
  per-user isolation, and resource lifecycle are first-class concerns, not
  afterthoughts. (See open questions Q6–Q7.)

### D2 — Scope: one thin vertical slice first, built on pluggable seams
- v1 path: `upload → recursive chunker (configurable) → local embed → Chroma →
  one query translation (multi-query) → top-k retrieval → generate`.
- Every stage sits behind a clean interface so advanced techniques
  (HyDE, RAG-fusion, RAPTOR, re-rank, CRAG, routing, …) slot in later.
- Build the *seams* for "finetune everything"; populate them incrementally.

### D3 — Frontend: **Vite + React + TanStack Router + TanStack Query** (no TanStack Start)
- Backend is Python, so TanStack Start's server layer would only proxy to Python
  — two servers for zero benefit, plus Start's RSC is experimental "into early v1".
- Keep React, Router, and Query (all explicitly wanted); drop the unused server layer.
- Makes StyleX the supported, documented plain-Vite path rather than the unproven
  Start-with-RSC path.

### D4 — Embeddings: local model as the default, zero keys required
- Default embedding model runs locally on CPU (e.g. `fastembed` / `bge-small`),
  so the playground works with no embedding key.
- Provider embeddings optional later; local-vs-hosted embedding A/B is a teaching feature.

### D5 — Quality monitoring: **Phoenix (tracing) + RAGAS (reference-free metrics)**
- Users upload arbitrary files ⇒ no golden answers ⇒ quality = reference-free,
  LLM-as-judge metrics: **faithfulness**, **context relevance**, **answer relevance**.
- **Phoenix** (OSS, self-hostable, OpenTelemetry) for per-query stage tracing.
- **RAGAS** for the metrics. Both Python-native and framework-agnostic.

### D6 — Key custody: **client-only, never persisted, never logged**
- API keys stored in the user's browser, sent per-request over HTTPS, used in
  backend memory only, never written to disk or logs. No server-side custody.
- UI states plainly that the key transits the server in memory to reach the provider.

### D7 — Isolation + lifecycle: **anonymous per-session sandboxes, TTL, no login**
- Session = UUID cookie → isolated Chroma collection namespace + isolated file dir.
- TTL (e.g. 24h / on idle) garbage-collects files and vectors. Ephemeral by design.
- No accounts in v1 (keeps "try it now" friction-free).

### D8 — RAG orchestration: **thin explicit core; LlamaIndex for advanced retrievers; no LangChain backbone**
- Base pipeline (~200 lines) written explicitly so every knob maps 1:1 to a real
  parameter and every stage is traceable — the whole point of a playground.
- Reach for **LlamaIndex** for specific advanced retrievers later (RAPTOR,
  parent-doc, auto-merging). LangChain deliberately avoided as the backbone.
- *Owner's call (per your deferral): keeping this.* A playground's whole job is to
  expose and tune the mechanics; LangChain's abstractions would bury the very knobs
  we're exposing. The thin core is ~200 lines and every parameter maps 1:1 to a knob.

### D9 — LLM providers v1: **OpenAI-compatible adapter + native Anthropic**
- One OpenAI-compatible adapter (base-URL + key) covers OpenAI, OpenRouter, and
  local servers (Ollama, LM Studio, vLLM). Native Anthropic makes Claude first-class.
- More providers later behind the same interface.

### D10 — Frontend runtime: **static SPA; Tailwind; React Compiler**
- No SSR (no SEO/first-paint need for a playground). Vite builds static assets;
  all data via the Python API. Deploy = serve static files.
- **Tailwind CSS** for styling (replaces earlier StyleX pick).
- **React Compiler 1.0** (stable, React 19) via `@vitejs/plugin-react` 6+ with
  `reactCompilerPreset`; compiler plugin runs first in the Babel pipeline.
  - Caveat: React Compiler is orthogonal to Effect *only if* no Effect is built/run
    during render. Keep Effect in handlers / effects / fetch functions, never render.

## 3. Tech stack (so far)

| Layer | Choice |
|---|---|
| Frontend | Vite + React (+ React Compiler) + TanStack Router |
| Styling | Tailwind CSS |
| Server state | TanStack Query |
| Async orchestration | Effect (as a library: typed errors, retries, `Stream` for SSE) |
| API types | `openapi-typescript` from FastAPI OpenAPI; Effect `Schema` for SSE events |
| Backend | Python (HTTP API) |
| Vector DB | Chroma |
| Embeddings | Local default (fastembed / bge-small) |
| RAG orchestration | Thin explicit core + LlamaIndex (advanced retrievers) |
| LLM providers | OpenAI-compatible adapter + native Anthropic |
| Tracing / eval | Phoenix + RAGAS |
| Testing | pytest · Vitest + RTL · Playwright (e2e vs. a fake OpenAI-compatible LLM) |

### D11 — Backend framework: **FastAPI + Pydantic + Uvicorn**
- Async, native SSE/`StreamingResponse`, Pydantic validation, auto OpenAPI the
  TanStack Query client can consume.

### D12 — The **Run** is the central, immutable, comparable object
- A Run = frozen config + query + per-stage trace + eval scores, stored in the session.
- UI compares two runs side-by-side ("changed chunk size 500→1000, see what moved").
- This is the core of the playground and shapes both the API and the frontend.

### D13 — Chunker v1: knobs + **live chunk preview**
- Knobs: splitter type (recursive-character first), chunk size, overlap, separators.
- A preview pane shows actual chunk boundaries on the uploaded doc *before* embedding
  — the key teaching moment.

### D14 — Streaming: **two-phase response**
- Retrieval trace (retrieved chunks + scores) returned first; then the generated
  answer streams token-by-token over SSE. Lets users attribute problems to
  retrieval vs generation.

### D15 — Eval: **on-demand, default off, BYO LLM as judge**
- RAGAS metrics are LLM-as-judge and cost extra calls on the user's key, so scoring
  is an explicit "Score this run" action (off by default), judged by the same provider.

### D16 — File handling: **PDF / TXT / MD, ≤5 MB/file, ≤10 files/session**
- PDF extraction via `pypdf` / `pymupdf`. Small caps protect the shared host.

### D17 — Repo layout: **monorepo**
- `frontend/` (Vite SPA), `backend/` (FastAPI), `docker-compose.yml`, `docs/` at root.
- OpenAPI from FastAPI → typed client in the frontend.

### D18 — Deploy: **single-host Docker Compose**
- Services: `backend` (FastAPI), `chroma` (persistent, per-session collections),
  `phoenix` (tracing UI), static SPA — all behind one reverse proxy (Caddy/nginx).
- No k8s / managed services until load demands it.

### D19 — Data layer: **TanStack Query for server state; Effect as an orchestration library; no effect-atom**
- **TanStack Query** always owns server state: upload, config, run history, cache,
  invalidation.
- **Effect** is used as a plain library inside `queryFn` and the streaming hook —
  typed pipeline errors, retry policies, and `Stream` for the two-phase SSE (D14).
- **No effect-atom, no second cache.** Avoids the WIP-binding risk and dual-cache smell.

### D20 — API contract: **`openapi-typescript` + surgical Effect `Schema`**
- Plain TS types generated from FastAPI's OpenAPI (single source of truth, auto-synced).
- Effect `Schema` only where runtime decoding earns it — notably SSE event parsing.

### D21 — Test layers: **pytest + Vitest/RTL + Playwright**
- **pytest** — thin RAG core (chunker boundaries, provider adapters, retrieval) and
  FastAPI endpoints via `TestClient`.
- **Vitest + React Testing Library** — components and hooks.
- **Playwright** — full-browser e2e against a running stack.

### D22 — E2E against a **fake OpenAI-compatible LLM server**; real embeddings + real Chroma
- E2E can't call a real provider (no CI key, real cost, non-deterministic). The
  OpenAI-compatible adapter (D9) lets e2e point its base-URL at a tiny **fake LLM
  server** returning deterministic completions.
- Local embeddings (D4) and Chroma are free/local, so e2e exercises the *entire real
  pipeline* (upload → chunk → embed → retrieve → generate → trace) deterministically,
  stubbing only the paid LLM call.

### D23 — E2E scope: **one happy-path journey, full stack in CI**
- Journey: upload PDF → chunk preview → run query → retrieval trace + streamed answer
  → score run → compare two runs side-by-side.
- Run in CI by bringing up the actual Compose stack (+ `fake-llm`) and driving it.
- Edge cases (caps exceeded, bad key, empty retrieval) added incrementally.

## 4. v1 build order

1. **Skeleton** — monorepo, FastAPI "hello", Vite + React SPA (React Compiler +
   Tailwind + TanStack Router + Query) "hello", docker-compose wiring,
   `openapi-typescript` client generation from FastAPI's OpenAPI.
2. **Session + upload** — anonymous session cookie, file sandbox dir, upload endpoint
   with format/size caps, PDF/TXT/MD extraction.
3. **Chunk + preview** — recursive-character chunker with size/overlap/separator knobs,
   live chunk-preview pane.
4. **Embed + index** — local embedding model (fastembed/bge-small), per-session Chroma
   collection.
5. **Retrieve + generate** — multi-query translation, top-k retrieval, two-phase
   streaming response (trace first, then SSE generation). BYO LLM: OpenAI-compatible
   adapter + native Anthropic.
6. **Runs** — immutable Run records (config + query + trace + scores), session history,
   two-up compare.
7. **Observability** — Phoenix tracing wired through every stage.
8. **Eval** — RAGAS reference-free metrics as an on-demand "Score this run" action.
9. **TTL cleanup** — garbage-collect idle sessions' files + collections.
10. **Tests** — pytest (core + API) and Vitest/RTL (components) alongside each step
    above; a `fake-llm` service (OpenAI-compatible, deterministic) + a CI
    `docker-compose` override; one Playwright happy-path e2e (D23) gating CI.

Then, on the pluggable seams, incrementally: HyDE / RAG-fusion / decomposition /
step-back, re-rank / CRAG, routing, RAPTOR / parent-doc (via LlamaIndex), provider
embeddings.

## 5. Explicitly out of scope for v1

- User accounts / login / durable named projects (D7 — anonymous + ephemeral).
- Server-side key storage (D6 — client-only).
- LangChain as the backbone (D8).
- SSR / RSC (D10 — static SPA).
- Query construction (text-to-SQL / Cypher / self-query), graph & relational DBs —
  the Chroma/vectorstore path only in v1.
- docx/pptx/html ingestion, web scraping (D16).
- Kubernetes / managed cloud services (D18).

## 6. Research notes

- **StyleX + plain Vite:** supported via `@stylexjs/unplugin` (`stylex.vite()`),
  actively maintained (0.19.2, Nov 2026). Some open SSR-related issues
  (#2007, #1918, #1415). Unplugin is ~1yr old (shipped 0.17.0, late 2025).
- **TanStack Start RSC:** experimental, "remains so into early v1" — avoided by D3.
- **React Compiler:** 1.0 GA (Oct 2025), production-ready, React 19. Vite via
  `@vitejs/plugin-react` 6+ + `reactCompilerPreset`.
- **Effect:** 4.x, stable (Sep/Oct 2026), TS effect system (typed errors, DI via
  services/layers, fibers, `Stream`, `Schema`).
  - **No official React binding.** Community option `@effect-atom/atom-react`
    (single maintainer, docs "Work In Progress", v3-era examples) — immature.
  - effect-atom has its own server-state cache → **overlaps TanStack Query**
    (two caches if both used; no official guidance on combining).
  - Effect `Schema` generates OpenAPI *from* Effect; it does **not** import our
    FastAPI OpenAPI. Contract types would be hand-written or codegen'd separately.

## 7. Implementation tooling (as built — ticket 01)

- **Node 24** (`.nvmrc`), **bun** as the frontend package manager, **uv** for the
  backend (`[tool.uv] package = false`, dev deps in `[dependency-groups]`).
- **Vite 8** (Rolldown) + **@vitejs/plugin-react 6** (oxc-based). React Compiler is
  enabled via the plugin's `compiler: true` option (requires `oxc-transform-react`),
  **not** a Babel `reactCompilerPreset` block — the plugin moved to oxc on the Vite 8
  line. This supersedes D10's "`@vitejs/plugin-react` 6+ with `reactCompilerPreset`,
  compiler plugin runs first in the Babel pipeline" mechanics; the *intent* (React
  Compiler 1.0 on, React 19) is unchanged.
- **Tailwind v4** via `@tailwindcss/vite` (`@import "tailwindcss"` in CSS).
- **Vitest 5** (+ RTL, jsdom) for the frontend; **pytest** (+ FastAPI `TestClient`,
  httpx) for the backend.
- **Single entry point** via **Caddy** (D18): serves the built SPA and reverse-proxies
  `/api/*` → `backend:8000`. In local dev the Vite server proxies `/api/*` instead, so
  the client always calls relative `/api/...` in both environments.
- Typed client generated by `openapi-typescript` from the backend's `/openapi.json`
  (`bun run gen:api`, backend must be running) → `src/api/schema.d.ts`.
