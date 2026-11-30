import asyncio
import contextlib
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.cleanup import sweep_forever
from app.config import data_root
from app.errors import UploadError
from app.session import ttl_seconds
from app.tracing import setup_tracing
from app.routes_ask import router as ask_router
from app.routes_score import router as score_router
from app.routes_files import index_router, retrieve_router, router as files_router, runs_router

@asynccontextmanager
async def lifespan(_: FastAPI):
    """Background idle-TTL sweep (D7). SESSION_SWEEP_MINUTES=0 disables it."""
    try:
        minutes = float(os.environ.get("SESSION_SWEEP_MINUTES", "15"))
    except ValueError:
        minutes = 15.0
    task = asyncio.create_task(sweep_forever(data_root(), ttl_seconds(), minutes * 60)) if minutes > 0 else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="RAG Playground API", version="0.1.0", lifespan=lifespan)
setup_tracing()  # no-op unless PHOENIX_COLLECTOR_ENDPOINT is set; never raises

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(files_router)
app.include_router(index_router)
app.include_router(retrieve_router)
app.include_router(ask_router)
app.include_router(runs_router)
app.include_router(score_router)


@app.exception_handler(UploadError)
async def upload_error(_: Request, exc: UploadError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default body echoes each error's `input`, which would reflect a BYO API key back
    # (and into any proxy log). Drop input/ctx.
    errors = [{k: v for k, v in e.items() if k not in ("input", "ctx", "url")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


class Health(BaseModel):
    status: str
    message: str


@app.get("/api/health", response_model=Health, tags=["system"])
def health() -> Health:
    return Health(status="ok", message="RAG Playground backend is alive")
