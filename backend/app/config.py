import os
from pathlib import Path


def data_root() -> Path:
    """Root for all on-disk state (sessions, Chroma, model cache); also a FastAPI dependency."""
    return Path(os.environ.get("DATA_DIR", "./data")).resolve()
