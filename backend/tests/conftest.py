import pytest
from fastapi.testclient import TestClient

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
