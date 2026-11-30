import contextlib
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

import chromadb
from chromadb.api.client import SharedSystemClient
from chromadb.errors import NotFoundError

from app.chunking import Splitter
from app.embeddings import Embedder

BATCH = 64
TEMP_PREFIX = "tmp_"


class ChromaStore:
    """Owns the single embedded Chroma client for a data root, so it is built once, not per request.

    The lock serializes collection swaps and reads so a status poll can never observe the
    window between deleting the old collection and renaming the new one into place.
    """

    def __init__(self, root: Path) -> None:
        path = root / "chroma"
        self.path = path
        path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(path))
        self.lock = threading.Lock()
        # No rebuild is in flight yet in this process, so any temp collection is an orphan from a
        # crashed or killed earlier run.
        for col in self.client.list_collections():
            if col.name.startswith(TEMP_PREFIX):
                self.client.delete_collection(col.name)


_stores: dict[Path, ChromaStore] = {}
_stores_lock = threading.Lock()


def get_store(root: Path) -> ChromaStore:
    with _stores_lock:
        store = _stores.get(root)
        # Rebuild if the data dir was wiped under a running process (a stale client would fail forever).
        if store is None or not store.path.exists():
            if store is not None:
                # Chroma caches its System per path; release it or the new client reuses the dead one.
                with contextlib.suppress(Exception):
                    store.client.close()
            store = _stores[root] = ChromaStore(root)
        return store


def reset_stores() -> None:
    """Drop cached clients and Chroma's own system cache (test isolation; closes sqlite handles)."""
    with _stores_lock:
        _stores.clear()
    SharedSystemClient.clear_system_cache()


class SessionIndex:
    """One Chroma collection per session (D7)."""

    def __init__(self, store: ChromaStore, sid: str) -> None:
        self._store = store
        self.collection_name = f"s_{uuid.UUID(sid).hex}"

    def count(self) -> int:
        with self._store.lock:
            try:
                return self._store.client.get_collection(self.collection_name).count()
            except NotFoundError:
                return 0

    def query(self, vectors: list[list[float]], k: int) -> list[list[dict]]:
        """Top-k per query vector as plain rows; an unindexed session yields empty lists."""
        with self._store.lock:
            try:
                col = self._store.client.get_collection(self.collection_name)
            except NotFoundError:
                return [[] for _ in vectors]
            n = col.count()
            if n == 0:
                return [[] for _ in vectors]
            # Collections built before the cosine switch use Chroma's default squared-L2 space;
            # for unit-length embeddings cosine similarity is 1 - d/2 there.
            scale = 1.0 if (col.metadata or {}).get("hnsw:space") == "cosine" else 0.5
            res = col.query(
                query_embeddings=vectors,
                n_results=min(k, n),
                include=["documents", "metadatas", "distances"],
            )
        out: list[list[dict]] = []
        for ids, docs, metas, dists in zip(
            res["ids"], res["documents"], res["metadatas"], res["distances"]
        ):
            out.append(
                [
                    {
                        "chunk_id": cid,
                        "file_id": m["file_id"],
                        "file_name": m["file_name"],
                        "chunk_index": m["chunk_index"],
                        "start": m["start"],
                        "end": m["end"],
                        "text": doc,
                        "score": round(1.0 - dist * scale, 6),  # distance -> cosine similarity
                    }
                    for cid, doc, m, dist in zip(ids, docs, metas, dists)
                ]
            )
        return out

    def rebuild(
        self,
        docs: list[tuple[str, str, str]],  # (file_id, file_name, text)
        splitter: Splitter,
        embedder: Embedder,
        commit: Callable[[], None] | None = None,
        rollback: Callable[[], None] | None = None,
    ) -> int:
        """Replace the session's vectors with freshly embedded chunks; returns the vector count.

        `commit` runs under the store lock just before the swap and `rollback` undoes it if the swap
        then fails, so state describing the index (e.g. its config) changes together with it. If
        `commit` itself raises, nothing has been swapped and the old index stays live.

        Everything fallible (embedding, writing) happens against a temporary collection; the live
        collection is only touched by the final swap, so a failure leaves the old index intact.
        """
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
        vectors: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            vectors.extend(embedder.embed(texts[i : i + BATCH]))

        client = self._store.client
        temp_name = f"{TEMP_PREFIX}{uuid.uuid4().hex}"
        temp = client.create_collection(temp_name, metadata={"embedder": embedder.name, "hnsw:space": "cosine"})
        try:
            for i in range(0, len(ids), BATCH):
                s = slice(i, i + BATCH)
                temp.add(ids=ids[s], documents=texts[s], embeddings=vectors[s], metadatas=metas[s])
            with self._store.lock:
                if commit is not None:
                    commit()
                try:
                    self._swap_in(temp)
                except BaseException:
                    if rollback is not None:
                        with contextlib.suppress(Exception):
                            rollback()
                    raise
            return temp.count()
        except BaseException:
            # Best effort: never let a cleanup failure mask the original error.
            with contextlib.suppress(Exception):
                client.delete_collection(temp_name)
            raise

    def _swap_in(self, temp) -> None:
        """Rename `temp` over the live collection; the old one is kept aside until the rename succeeds."""
        client = self._store.client
        backup_name = f"{TEMP_PREFIX}old_{uuid.uuid4().hex}"
        try:
            old = client.get_collection(self.collection_name)
        except NotFoundError:
            old = None
        if old is not None:
            old.modify(name=backup_name)
        try:
            temp.modify(name=self.collection_name)
        except BaseException:
            if old is not None:
                old.modify(name=self.collection_name)
            raise
        if old is not None:
            with contextlib.suppress(Exception):
                client.delete_collection(backup_name)
