# 10: TTL cleanup

**What to build:** Sessions are ephemeral by design, so the shared host doesn't fill up. After a session passes its TTL (e.g. 24h / idle), a background cleanup garbage-collects that session's files and its Chroma collection, reclaiming space. Verifiable: an expired session's files and vectors are gone, and a live session's are untouched.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] TTL policy on sessions (e.g. 24h / on idle), tracked per session (D7).
- [ ] Background garbage collection that deletes an expired session's sandbox file directory and its per-session Chroma collection (D7).
- [ ] Cleanup is isolated: only the expired session's data is removed; other sessions are untouched (D1/D7).
- [ ] Cleanup is safe to run repeatedly and does not disrupt active sessions.
- [ ] pytest covers an expired session being collected (files + collection gone) and a live session being preserved.
