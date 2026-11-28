import os
from pathlib import Path

from fastapi import APIRouter, Depends, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.extract import extract_text
from app.session import session_id
from app.storage import FileRecord, SessionStore
from app.uploads import MAX_BYTES, check_size, check_type, display_name

router = APIRouter(prefix="/api/files", tags=["files"])


class FileOut(BaseModel):
    id: str
    name: str
    ext: str
    size: int
    chars: int


def data_root() -> Path:
    return Path(os.environ.get("DATA_DIR", "./data")).resolve()


def store_for(root: Path = Depends(data_root), sid: str = Depends(session_id)) -> SessionStore:
    return SessionStore(root, sid)


def _out(rec: FileRecord) -> FileOut:
    return FileOut(id=rec.id, name=rec.name, ext=rec.ext, size=rec.size, chars=rec.chars)


@router.get("", response_model=list[FileOut])
def list_files(store: SessionStore = Depends(store_for)) -> list[FileOut]:
    return [_out(r) for r in store.list()]


@router.post("", response_model=FileOut, status_code=201)
async def upload_file(
    file: UploadFile,
    store: SessionStore = Depends(store_for),
) -> FileOut:
    name = display_name(file.filename)
    # Read one byte past the cap so oversize is detected without buffering more.
    data = await file.read(MAX_BYTES + 1)
    check_size(name, len(data))
    ext = check_type(name, data[:8])
    store.check_slot(name)
    text = await run_in_threadpool(extract_text, name, ext, data)
    return _out(await run_in_threadpool(store.add, name=name, ext=ext, data=data, text=text))
