# 08: Observability — Phoenix tracing

**What to build:** Every stage of a query is observable as a trace. The pipeline emits OpenTelemetry spans for each stage (query translation, retrieval, generation), and the user can open the Phoenix UI and inspect a per-query, per-stage breakdown of what happened.

**Blocked by:** 06

**Status:** ready-for-agent

- [ ] Phoenix wired as a Compose service (self-hosted, OSS) alongside the backend (D5, D18).
- [ ] The thin RAG core emits OpenTelemetry spans for each stage of a query — query translation, retrieval, generation — so a single query shows as a stage-by-stage trace (D5).
- [ ] Spans carry enough attributes (knob values, k, model, timings) to make a trace diagnostically useful.
- [ ] Documented how to reach the Phoenix UI from the running stack and find a given query's trace.
- [ ] Tracing is non-fatal: if Phoenix is down, the pipeline still serves queries.
