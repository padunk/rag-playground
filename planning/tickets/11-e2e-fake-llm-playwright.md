# 11: E2E — fake-llm + Playwright happy path

**What to build:** One deterministic, full-stack end-to-end test that gates CI. A tiny fake OpenAI-compatible LLM server returns deterministic completions, and a Playwright test drives the real Compose stack through the whole happy-path journey — exercising real local embeddings and real Chroma while stubbing only the paid LLM call.

**Blocked by:** 09

**Status:** ready-for-agent

- [ ] A `fake-llm` service: tiny OpenAI-compatible server returning deterministic completions, pointed at via the adapter's base-URL (D22).
- [ ] CI `docker-compose` override that brings up the actual stack plus `fake-llm` (D22, D18).
- [ ] One Playwright happy-path journey: upload PDF → chunk preview → run query → retrieval trace + streamed answer → score run → compare two runs side by side (D23).
- [ ] The journey runs against real local embeddings (D4) and real Chroma — only the paid LLM call is stubbed — so the entire real pipeline is exercised deterministically (D22).
- [ ] The e2e gates CI; the harness is structured so edge cases (caps exceeded, bad key, empty retrieval) can be added incrementally (D23).
