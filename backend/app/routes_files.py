import logging
from pathlib import Path

from fastapi import APIRouter, Depends, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator

from app.chunking import DEFAULT_SEPARATORS, SPLITTERS, build_splitter
from app.config import data_root
from app.errors import UploadError
from app.embeddings import Embedder, get_embedder
from app.extract import extract_text
from app.index import SessionIndex, get_store
from app.retrieval import Trace, retrieve
from app.runs import (
    ChunkingConfig,
    IndexConfig,
    LlmConfig,
    Run,
    RunConfig,
    RunError,
    RunStore,
    RunSummary,
    RunTrace,
)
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
# Embedding runs on CPU and holds every vector in memory, so indexing is capped far below preview.
MAX_INDEX_CHUNKS = 20_000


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


class IndexOut(BaseModel):
    vector_count: int
    file_count: int
    model: str


index_router = APIRouter(prefix="/api/index", tags=["index"])


def index_for(root: Path = Depends(data_root), sid: str = Depends(session_id)) -> SessionIndex:
    return SessionIndex(get_store(root), sid)


def runs_for(root: Path = Depends(data_root), sid: str = Depends(session_id)) -> RunStore:
    return RunStore(root, sid)


@index_router.get("", response_model=IndexOut)
async def index_status(
    idx: SessionIndex = Depends(index_for),
    embedder: Embedder = Depends(get_embedder),
    store: SessionStore = Depends(store_for),
) -> IndexOut:
    return IndexOut(
        vector_count=await run_in_threadpool(idx.count),
        file_count=len(await run_in_threadpool(store.list)),
        model=embedder.name,
    )


@index_router.post("", response_model=IndexOut)
async def build_index(
    params: ChunkParams,
    runs: RunStore = Depends(runs_for),
    idx: SessionIndex = Depends(index_for),
    embedder: Embedder = Depends(get_embedder),
    store: SessionStore = Depends(store_for),
) -> IndexOut:
    files = await run_in_threadpool(store.list)
    docs = []
    estimated = 0.0
    for f in files:
        text = await run_in_threadpool(store.read_text, f.id)
        if text is None:
            continue
        estimated += len(text) / params.chunk_size
        if estimated > MAX_INDEX_CHUNKS:
            raise UploadError(
                422,
                "too_many_chunks",
                "Chunk size would produce too many chunks to embed. Increase the chunk size.",
            )
        docs.append((f.id, f.name, text))
    splitter = build_splitter(
        params.splitter,
        chunk_size=params.chunk_size,
        overlap=params.overlap,
        separators=params.separators,
    )
    config = IndexConfig(
        chunking=ChunkingConfig(
            splitter=params.splitter,
            chunk_size=params.chunk_size,
            overlap=params.overlap,
            separators=params.separators,
        ),
        embedder=embedder.name,
    )
    # The config is written under the swap's lock (and restored if the swap fails), so the index and its
    # recorded config change together.
    previous = await run_in_threadpool(runs.load_index_config)
    count = await run_in_threadpool(
        idx.rebuild,
        docs,
        splitter,
        embedder,
        lambda: runs.save_index_config(config),
        (lambda: runs.save_index_config(previous)) if previous is not None else None,
    )
    return IndexOut(vector_count=count, file_count=len(docs), model=embedder.name)


MAX_QUERY_CHARS = 2_000
MAX_K = 50


class RetrieveParams(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    k: int = Field(4, ge=1, le=MAX_K)
    multi_query: bool = True

    @model_validator(mode="after")
    def _strip(self) -> "RetrieveParams":
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("query must not be blank")
        return self


class HitOut(BaseModel):
    chunk_id: str
    file_id: str
    file_name: str
    chunk_index: int
    start: int
    end: int
    text: str
    score: float
    matched_queries: list[int]


class RetrievalTrace(BaseModel):
    run_id: str | None = None
    queries: list[str]
    k: int
    multi_query: bool
    translator: str
    hits: list[HitOut]


retrieve_router = APIRouter(prefix="/api/retrieve", tags=["retrieve"])


@retrieve_router.post("", response_model=RetrievalTrace)
async def retrieve_chunks(
    params: RetrieveParams,
    idx: SessionIndex = Depends(index_for),
    embedder: Embedder = Depends(get_embedder),
    runs: RunStore = Depends(runs_for),
) -> RetrievalTrace:
    trace = await run_in_threadpool(
        retrieve, idx, embedder, params.query, k=params.k, multi_query=params.multi_query
    )
    # Bookkeeping must not fail a retrieval that already succeeded (mirrors /api/ask).
    try:
        run_id: str | None = (
            await run_in_threadpool(record_run, runs, params, trace, answer=None, status="retrieved")
        ).id
    except Exception:
        logging.getLogger(__name__).exception("Failed to record run")
        run_id = None
    return RetrievalTrace(
        run_id=run_id,
        queries=trace.queries,
        k=trace.k,
        multi_query=trace.multi_query,
        translator=trace.translator,
        hits=[HitOut(**vars(h)) for h in trace.hits],
    )


def record_run(
    runs: RunStore,
    params: "RetrieveParams",
    trace: Trace,
    *,
    answer: str | None,
    status: str,
    error: RunError | None = None,
    llm: LlmConfig | None = None,
) -> Run:
    """Freeze this query's config + trace (+ answer) into an immutable Run."""
    config = RunConfig(
        query=params.query,
        k=params.k,
        multi_query=params.multi_query,
        translator=trace.translator,
        index=runs.load_index_config(),
        llm=llm,
    )
    run_trace = RunTrace.model_validate(
        {"queries": trace.queries, "hits": [vars(h) for h in trace.hits]}
    )
    return runs.add(config=config, trace=run_trace, answer=answer, status=status, error=error)


runs_router = APIRouter(prefix="/api/runs", tags=["runs"])


@runs_router.get("", response_model=list[RunSummary])
async def list_runs(runs: RunStore = Depends(runs_for)) -> list[RunSummary]:
    return await run_in_threadpool(runs.list)


@runs_router.get("/{run_id}", response_model=Run)
async def get_run(run_id: str, runs: RunStore = Depends(runs_for)) -> Run:
    run = await run_in_threadpool(runs.get, run_id)
    if run is None:
        raise UploadError(404, "not_found", "That run is not in this session.")
    return run
