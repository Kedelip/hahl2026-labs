"""FastAPI application: hello endpoint, health check, notes API and Prometheus metrics."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import __version__, db
from app.config import setup_logging
from app.metrics import METRICS_PATH, PrometheusMiddleware, metrics_endpoint

setup_logging()
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.init_pool()
    log.info("Service started, version %s", __version__)
    yield
    # Runs after SIGTERM/SIGINT: uvicorn stops accepting connections,
    # waits for in-flight requests and then executes this block.
    await db.close_pool()
    log.info("Service stopped gracefully")


app = FastAPI(title="HAHL2026 lab service", version=__version__, lifespan=lifespan)
app.add_middleware(PrometheusMiddleware)
app.add_api_route(METRICS_PATH, metrics_endpoint, methods=["GET"], include_in_schema=False)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class NoteOut(BaseModel):
    id: int
    text: str
    created_at: str


@app.get("/api/v1/hello")
async def hello() -> dict[str, str]:
    return {"message": "hello"}


@app.get("/api/v1/work")
async def work(iterations: int = Query(default=20000, ge=1, le=5_000_000)) -> dict[str, int]:
    """Synthetic CPU-bound endpoint for load tests (no I/O, pure computation)."""
    acc = 0
    for i in range(iterations):
        acc = (acc + i * i) % 1_000_003
    return {"iterations": iterations, "result": acc}


@app.get("/health")
async def health() -> JSONResponse:
    """Readiness: 200 when PostgreSQL is reachable, 503 otherwise.

    Used by the Docker HEALTHCHECK, so the container becomes "unhealthy"
    when the database is down.
    """
    if await db.ping():
        return JSONResponse({"status": "ok", "database": "up", "version": __version__})
    return JSONResponse(
        {"status": "unavailable", "database": "down", "version": __version__},
        status_code=503,
    )


@app.post("/api/v1/notes", status_code=201, response_model=NoteOut)
async def create_note(note: NoteIn) -> dict:
    try:
        return await db.add_note(note.text)
    except db.DatabaseUnavailable:
        raise HTTPException(status_code=503, detail="database unavailable") from None


@app.get("/api/v1/notes", response_model=list[NoteOut])
async def get_notes(limit: int = Query(default=20, ge=1, le=100)) -> list[dict]:
    try:
        return await db.list_notes(limit)
    except db.DatabaseUnavailable:
        raise HTTPException(status_code=503, detail="database unavailable") from None
