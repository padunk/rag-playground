# 05: Retrieve + trace

**What to build:** The user asks a question and sees exactly what the retriever found, before any answer is generated. The query is expanded via multi-query translation, top-k chunks are retrieved from the session's Chroma collection, and the UI shows the retrieved chunks with their similarity scores — the first phase of the two-phase response.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] Multi-query translation as the v1 query-translation step, behind a seam so HyDE / RAG-fusion / decomposition / step-back can slot in later (D2).
- [ ] Top-k retrieval against the session's Chroma collection, with k and the translation on/off state as tunable knobs mapping 1:1 to parameters (D8).
- [ ] Retrieval trace returned as the first phase of the response: the retrieved chunks, their scores, and the expanded queries used (D14).
- [ ] UI renders the retrieval trace (chunks + scores) on its own, so the user can judge retrieval quality independent of generation.
- [ ] pytest covers retrieval and trace shape against real embeddings + real Chroma on a known corpus (ordering, k, empty-retrieval case).
