import os
import threading
from pathlib import Path
from typing import Protocol

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class Embedder(Protocol):
    """Seam for swapping local vs. provider embeddings (D2, D4)."""

    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FastEmbedEmbedder:
    """Local CPU embeddings via fastembed; weights download lazily on first use."""

    def __init__(self, model: str = DEFAULT_MODEL, cache_dir: Path | None = None) -> None:
        self.name = model
        self._cache_dir = cache_dir
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(
                    model_name=self.name,
                    cache_dir=str(self._cache_dir) if self._cache_dir else None,
                )
            return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._load().embed(texts)]


_default: FastEmbedEmbedder | None = None


def get_embedder() -> Embedder:
    """Process-wide embedder (model loaded once). Overridden in tests via dependency_overrides."""
    global _default
    if _default is None:
        root = Path(os.environ.get("DATA_DIR", "./data")).resolve()
        _default = FastEmbedEmbedder(cache_dir=root / "models")
    return _default
