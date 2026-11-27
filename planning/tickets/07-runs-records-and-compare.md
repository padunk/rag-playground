# 07: Runs — records + two-up compare

**What to build:** Every query becomes a durable, immutable Run the user can revisit and compare. A Run freezes its full config + query + per-stage trace (+ scores when present) and lands in the session's run history; the user picks two runs and sees them side by side ("changed chunk size 500→1000, see what moved"). This is the core comparable object of the playground.

**Blocked by:** 06

**Status:** ready-for-agent

- [ ] Run = frozen config + query + per-stage trace + (optional) eval scores, immutable once created, stored in the session (D12).
- [ ] Run history for the session, owned by TanStack Query with correct invalidation on new runs (D19).
- [ ] Two-up compare view: select any two runs and see configs, retrieval traces, and answers side by side, with the config deltas made obvious (D12).
- [ ] Run shape is designed to later hold eval scores without breaking (forward-compatible with ticket 09).
- [ ] pytest covers Run immutability and persistence; Vitest/RTL covers history + two-up compare rendering.
