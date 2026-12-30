# backend/app/main.py
from __future__ import annotations
import logging, os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.db.database import engine
from app.db.models import Base
from app.modules.knowledge_base.router import router as kb_router
from app.modules.patient.router import router as patient_router
from app.modules.auth.router import router as auth_router
from app.modules.chat.router import router as chat_router
from app.modules.users.router import router as users_router
from app.modules.classes.router import router as classes_router
from app.modules.tasks.router import router as tasks_router
from app.modules.home.router import router as home_router
from app.modules.anamnese.router import router as anamnese_router
from app.modules.notifications.router import router as internal_router

log = logging.getLogger(__name__)

app = FastAPI(
    title="Ausculta API",
    description="Plataforma de anamnese com pacientes virtuais — PPGCC/UFPI",
    version="0.1.0",
)

ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173").split(",")
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

app.include_router(auth_router, prefix="/api/v1")
app.include_router(kb_router, prefix="/api/v1")
app.include_router(patient_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(classes_router, prefix="/api/v1")
app.include_router(tasks_router, prefix="/api/v1")
app.include_router(home_router, prefix="/api/v1")
app.include_router(anamnese_router, prefix="/api/v1")
app.include_router(internal_router, prefix="/api/v1")


@app.on_event("startup")
async def on_startup() -> None:
    import re
    from sqlalchemy import text
    db_url = os.environ.get("DATABASE_URL", "not set")
    db_host = re.search(r'@([^:/]+)', db_url)
    log.warning(f"[DB] Connecting to host: {db_host.group(1) if db_host else 'unknown'}")
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.run_sync(Base.metadata.create_all)
        log.warning("[DB] Database tables ready — startup OK")
    except Exception as e:
        log.error(f"[DB] Startup connection failed: {e.__class__.__name__}: {e}")
        log.error("[DB] Service running WITHOUT database — endpoints may fail")


@app.get("/")
async def root():
    return {"status": "ok", "service": "anamnese-facil-api"}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "anamnese-facil-api"}
