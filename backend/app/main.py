"""Virtual Exhibition Booth Designer & AI Studio — FastAPI entrypoint.

Aturan keras [00]: tidak ada model AI lokal di VPS ini; semua inferensi lewat API eksternal.
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import ai, assets, auth, health, placements, projects, references, admin, webhooks
from app.core.config import settings

app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(health.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(assets.router, prefix="/api")
app.include_router(placements.router, prefix="/api")
app.include_router(references.router, prefix="/api")
app.include_router(ai.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(webhooks.router, prefix="/api")

# Sajikan media lokal HANYA saat STORAGE_BACKEND=local (development).
# Produksi: URL aset menunjuk ke R2/S3 eksternal, bukan disk VPS.
if settings.storage_backend == "local" and settings.environment.lower() not in {"production", "prod"}:
    media_root = Path(settings.storage_local_root).resolve()
    media_root.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=media_root), name="media")


@app.get("/")
async def root() -> dict:
    return {
        "service": settings.app_name,
        "docs": "/api/docs",
        "health": "/api/health",
        "projects": "/api/projects",
        "assets": "/api/assets",
        "storage_backend": settings.storage_backend,
    }
