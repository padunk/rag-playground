# 02: Session + upload

**What to build:** A first-time visitor gets an anonymous, isolated session with no login, and can upload documents into their own sandbox. The user picks a PDF/TXT/MD file in the UI; the backend stores it in a per-session file directory, extracts its text, and the UI confirms acceptance — or rejects the file with a clear message when a cap is exceeded.

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] Anonymous session: UUID session cookie issued on first visit, mapping to an isolated file sandbox directory; no accounts (D7).
- [ ] Upload endpoint enforcing caps: PDF/TXT/MD only, ≤5 MB per file, ≤10 files per session; over-cap uploads rejected with an actionable error (D16).
- [ ] Text extraction for each format (PDF via pypdf/pymupdf; plain read for TXT/MD) (D16).
- [ ] One session's files are never visible to another session (per-user isolation, D1/D7).
- [ ] Upload UI: file picker, per-file status, surfaced cap/validation errors; uploaded-file list reflects session state via TanStack Query.
- [ ] pytest covers cap enforcement (format, size, count) and extraction; Vitest/RTL covers the upload UI states.
