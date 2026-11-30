import threading
import uuid
from pathlib import Path

import chromadb
from chromadb.errors import NotFoundError

from app.chunking import Splitter
from app.embeddings import Embedder

BATCH = 64

# Serializes delete/create/add so concurrent rebuilds (double-click, two tabs) can't interleave.
_write_lock = threading.Lock()


class SessionIndex:
    """One Chroma collection per session (D7), in an embedded persistent store under <root>/chroma."""

    def __init__(self, root: Path, sid: str) -> None:
        self._root = root
        self.collection_name = f"s_{uuid.UUID(sid).hex}"

    def _client(self) -> chromadb.ClientAPI:
        path = self._root / "chroma"
        path.mkdir(parents=True, exist_ok=True)
        return chromadb.PersistentClient(path=str(path))

    def count(self) -> int:
        with _write_lock:
            try:
                return self._client().get_collection(self.collection_name).count()
            except NotFoundError:
                return 0

    def rebuild(
        self,
        docs: list[tuple[str, str, str]],  # (file_id, file_name, text)
        splitter: Splitter,
        embedder: Embedder,
    ) -> int:
        """Replace the session's vectors with freshly embedded chunks; returns the vector count."""
        ids: list[str] = []
        texts: list[str] = []
        metas: list[dict] = []
        for file_id, name, text in docs:
            for c in splitter.split(text):
                ids.append(f"{file_id}:{c.index}")
                texts.append(text[c.start : c.end])
                metas.append(
                    {"file_id": file_id, "file_name": name, "chunk_index": c.index, "start": c.start, "end": c.end}
                )
        # Embed first so a failure (e.g. model download) leaves the old index intact.
        vectors: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            vectors.extend(embedder.embed(texts[i : i + BATCH]))

        with _write_lock:
            client = self._client()
            try:
                client.delete_collection(self.collection_name)
            except NotFoundError:
                pass
            col = client.create_collection(self.collection_name, metadata={"embedder": embedder.name})
            for i in range(0, len(ids), BATCH):
                s = slice(i, i + BATCH)
                col.add(ids=ids[s], documents=texts[s], embeddings=vectors[s], metadatas=metas[s])
            return col.count()
