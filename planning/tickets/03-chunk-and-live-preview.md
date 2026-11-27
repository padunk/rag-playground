# 03: Chunk + live preview

**What to build:** The user tunes how an uploaded document is split and watches the result immediately. They adjust chunking knobs and a preview pane re-renders the actual chunk boundaries over the document text — the key teaching moment — all *before* anything is embedded.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] Recursive-character chunker in the thin explicit core, with every knob mapping 1:1 to a real parameter (D8): splitter type (recursive-character first), chunk size, overlap, separators (D13).
- [ ] Preview endpoint/computation that returns the real chunk boundaries for a chosen uploaded document given the current knobs — no embedding, no persistence.
- [ ] Live preview pane: changing a knob re-renders chunk boundaries (counts, sizes, where each chunk starts/ends) over the document (D13).
- [ ] Chunker exposed behind a clean interface so other splitter types can slot in later (D2).
- [ ] pytest covers boundary correctness (size, overlap, separator behaviour, edge cases like tiny/empty docs); Vitest/RTL covers the preview pane reacting to knob changes.
