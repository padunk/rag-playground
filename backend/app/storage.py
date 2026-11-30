import json
import threading
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from app.uploads import check_capacity

_lock = threading.Lock()


@dataclass(frozen=True)
class FileRecord:
    id: str
    name: str
    ext: str
    size: int
    chars: int


class SessionStore:
    """Per-session sandbox: <root>/sessions/<sid>/{manifest.json,files/}.

    `sid` must be a canonical UUID string (see session.py) — it is the only
    path component derived from the client, so nothing else can escape the root.
    """

    def __init__(self, root: Path, sid: str) -> None:
        self.dir = root / "sessions" / str(uuid.UUID(sid))
        self.files_dir = self.dir / "files"
        self.manifest_path = self.dir / "manifest.json"

    def _read(self) -> list[dict]:
        if not self.manifest_path.exists():
            return []
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def _write(self, rows: list[dict]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(rows), encoding="utf-8")
        tmp.replace(self.manifest_path)

    def list(self) -> list[FileRecord]:
        with _lock:
            return [FileRecord(**row) for row in self._read()]

    def read_text(self, file_id: str) -> str | None:
        with _lock:
            known = any(row["id"] == file_id for row in self._read())
        if not known:
            return None
        return (self.files_dir / f"{file_id}.txt").read_text(encoding="utf-8")

    def check_slot(self, name: str) -> None:
        with _lock:
            rows = self._read()
        check_capacity(name, [r["name"] for r in rows], len(rows))

    def add(self, *, name: str, ext: str, data: bytes, text: str) -> FileRecord:
        with _lock:
            rows = self._read()
            check_capacity(name, [r["name"] for r in rows], len(rows))
            file_id = uuid.uuid4().hex
            self.files_dir.mkdir(parents=True, exist_ok=True)
            # Stored under a generated id only; the client's filename never touches disk.
            if ext == "pdf":
                (self.files_dir / f"{file_id}.pdf").write_bytes(data)
            (self.files_dir / f"{file_id}.txt").write_text(text, encoding="utf-8")
            record = FileRecord(id=file_id, name=name, ext=ext, size=len(data), chars=len(text))
            rows.append(asdict(record))
            self._write(rows)
            return record
