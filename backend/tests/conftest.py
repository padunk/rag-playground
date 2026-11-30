import pytest
from fastapi.testclient import TestClient

from app.index import reset_stores
from app.main import app


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    root = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(root))
    return root


@pytest.fixture
def client(data_dir):
    """A fresh anonymous session (cookie jar) per client."""
    return TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_chroma_stores():
    """Don't accumulate open Chroma clients (one per tmp data dir) across tests."""
    yield
    reset_stores()
