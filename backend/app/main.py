from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.errors import UploadError
from app.routes_files import index_router, retrieve_router, router as files_router

app = FastAPI(title="RAG Playground API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(files_router)
app.include_router(index_router)
app.include_router(retrieve_router)


@app.exception_handler(UploadError)
async def upload_error(_: Request, exc: UploadError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


class Health(BaseModel):
    status: str
    message: str


@app.get("/api/health", response_model=Health, tags=["system"])
def health() -> Health:
    return Health(status="ok", message="RAG Playground backend is alive")
