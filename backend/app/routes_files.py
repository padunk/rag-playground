import os
from pathlib import Path

from fastapi import APIRouter, Depends, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator

from app.chunking import DEFAULT_SEPARATORS, SPLITTERS, build_splitter
from app.errors import UploadError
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


MAX_CHUNK_SIZE = 20_000
MAX_SEPARATORS = 20
MAX_SEPARATOR_LEN = 32
MAX_PREVIEW_CHUNKS = 100_000


class ChunkParams(BaseModel):
    splitter: str = "recursive_character"
    chunk_size: int = Field(1000, ge=1, le=MAX_CHUNK_SIZE)
    overlap: int = Field(200, ge=0)
    separators: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SEPARATORS), max_length=MAX_SEPARATORS
    )

    @model_validator(mode="after")
    def _check(self) -> "ChunkParams":
        if self.splitter not in SPLITTERS:
            raise ValueError(f"splitter must be one of: {', '.join(SPLITTERS)}")
        if self.overlap >= self.chunk_size:
            raise ValueError("overlap must be smaller than chunk_size")
        if any(len(s) > MAX_SEPARATOR_LEN for s in self.separators):
            raise ValueError(f"separators must be at most {MAX_SEPARATOR_LEN} characters")
        return self


class ChunkOut(BaseModel):
    index: int
    start: int
    end: int
    size: int


class ChunkPreview(BaseModel):
    file_id: str
    text: str
    chunk_count: int
    min_size: int
    max_size: int
    avg_size: float
    chunks: list[ChunkOut]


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


@router.post("/{file_id}/chunks/preview", response_model=ChunkPreview)
async def preview_chunks(
    file_id: str,
    params: ChunkParams,
    store: SessionStore = Depends(store_for),
) -> ChunkPreview:
    text = await run_in_threadpool(store.read_text, file_id)
    if text is None:
        raise UploadError(404, "not_found", "That file is not in this session.")
    if len(text) / params.chunk_size > MAX_PREVIEW_CHUNKS:
        raise UploadError(
            422,
            "too_many_chunks",
            "That chunk size would produce too many chunks for this document. Increase the chunk size.",
        )
    splitter = build_splitter(
        params.splitter,
        chunk_size=params.chunk_size,
        overlap=params.overlap,
        separators=params.separators,
    )
    chunks = await run_in_threadpool(splitter.split, text)
    sizes = [c.end - c.start for c in chunks]
    return ChunkPreview(
        file_id=file_id,
        text=text,
        chunk_count=len(chunks),
        min_size=min(sizes, default=0),
        max_size=max(sizes, default=0),
        avg_size=round(sum(sizes) / len(sizes), 1) if sizes else 0.0,
        chunks=[ChunkOut(index=c.index, start=c.start, end=c.end, size=c.end - c.start) for c in chunks],
    )
