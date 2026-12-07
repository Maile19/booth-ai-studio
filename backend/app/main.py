"""Virtual Exhibition Booth Designer & AI Studio — FastAPI entrypoint.

Aturan keras [00]: tidak ada model AI lokal di VPS ini; semua inferensi lewat API eksternal.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import ai, assets, auth, health, placements, projects, references, admin, webhooks, taxonomy, admin_taxonomy
from app.core.config import settings
from app.services.reference_jobs import reconcile_orphaned_jobs

def _configure_booth_logging() -> None:
    """Pastikan log `booth.*` level INFO sampai ke journalctl di bawah Uvicorn.

    Uvicorn tanpa `--log-level` membiarkan root logger di WARNING sehingga
    semua `logger.info("booth...")` hilang tak tercatat (temuan forensik
    Track 5). Handler khusus dipasang idempoten (sekali saja) pada namespace
    `booth` dengan `propagate = False` agar tidak duplikat via root dan
    logger pihak ketiga (uvicorn, httpx, sqlalchemy) tidak kebanjiran.
    Secret tetap aman: modul `booth.*` tidak pernah melog kredensial
    (lihat `_redact` di `meta_ai_image.py`).
    """
    booth_logger = logging.getLogger("booth")
    booth_logger.setLevel(logging.INFO)
    if not booth_logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        booth_logger.addHandler(handler)
    booth_logger.propagate = False


_configure_booth_logging()

logger = logging.getLogger("booth.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Rekonsiliasi job harvest yatim (queued/running) saat boot.

    Tanpa ini, job yang terputus restart akan tetap 'running' di SQLite dan
    menjebak frontend pada polling 4 detik selamanya. Fail-safe: kegagalan
    rekonsiliasi hanya dilog, tidak menggagalkan startup.
    """
    try:
        reconciled = await reconcile_orphaned_jobs()
        if reconciled:
            logger.warning(
                "startup: %d job harvest yatim ditandai failed", reconciled
            )
    except Exception:  # noqa: BLE001 - startup tidak pernah boleh gagal berkat ini
        logger.exception("startup: rekonsiliasi job harvest yatim gagal")
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(health.router)  # alias /health
app.include_router(health.router, prefix="/api")  # /api/health
app.include_router(projects.router, prefix="/api")
app.include_router(assets.router, prefix="/api")
app.include_router(placements.router, prefix="/api")
app.include_router(references.router, prefix="/api")
app.include_router(ai.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(webhooks.router, prefix="/api")
app.include_router(taxonomy.router, prefix="/api")
app.include_router(admin_taxonomy.router, prefix="/api")

# Sajikan media lokal saat STORAGE_BACKEND=local, termasuk production,
# agar referensi/aset yang URL-nya /media/... tetap dapat diakses.
if settings.storage_backend == "local":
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
