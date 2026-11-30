# 04: Embed + index

**What to build:** The user turns the previewed chunks into a searchable index with zero keys required. Chunks are embedded by a local model running on CPU and written to a Chroma collection that belongs to the user's session; the UI confirms indexing and shows how many vectors are now stored.

**Blocked by:** 03

**Status:** done

- [x] Local embedding model as the default (fastembed / bge-small), running on CPU with no embedding key required (D4).
- [x] Per-session Chroma collection namespace, isolated from other sessions (D7); indexing the session's chunks into that collection.
- [x] Embedder exposed behind a clean interface so provider embeddings / local-vs-hosted A/B can slot in later (D2, D4).
- [x] UI action to embed+index the current chunks, reporting progress and the resulting indexed vector count.
- [x] Re-indexing after a chunking change replaces, not duplicates, the session's vectors.
- [x] pytest covers embedding a known set of chunks and asserting collection contents/counts against real Chroma.
