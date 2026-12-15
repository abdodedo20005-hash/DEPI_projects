import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal, init_db
from app.models import Job
from app.routers import admin, applications, auth, cvs, hr, jobs, rag, scheduling

WEB_DIR = Path(__file__).resolve().parent.parent / "ui"
log = logging.getLogger("tawzeef")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.check_production()
    for name in settings.insecure_defaults():
        log.warning("%s is still the development default: fine for a demo, never for anything shared", name)
    init_db()
    if settings.app_env != "test":  # first start: build the search index if it is empty (never fatal)
        try:
            from app.rag.index import ensure_index

            with SessionLocal() as db:
                if not settings.use_supabase or db.scalar(select(Job.job_id).limit(1)) is not None:
                    ensure_index(db)
        except Exception:  # noqa: BLE001
            log.warning("RAG index could not be built at start-up", exc_info=True)
    yield


app = FastAPI(title="TawzeefAI", version="0.4.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(applications.router)
app.include_router(hr.router)
app.include_router(admin.router)
app.include_router(jobs.router)
app.include_router(rag.router)
app.include_router(scheduling.router)
if settings.use_supabase:
    app.include_router(cvs.router)

if WEB_DIR.is_dir():  # the web UI is served by the same process: one command, one port
    app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def home():
    index = WEB_DIR / "index.html"
    if index.is_file():
        return FileResponse(index)
    return {"status": "ok", "ui": "ui/index.html is missing", "docs": "/docs"}
