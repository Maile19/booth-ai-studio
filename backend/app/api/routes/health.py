from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import settings
from app.db.session import AsyncSessionLocal

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    """Liveness + readiness ringan: pastikan proses hidup DAN database terjangkau."""
    db_status = "ok"
    table_count: int | None = None
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
            result = await db.execute(
                text("SELECT COUNT(*) FROM sqlite_master WHERE type='table'")
            )
            table_count = int(result.scalar_one())
    except Exception as exc:  # noqa: BLE001 — status dilaporkan, bukan crash
        db_status = f"error: {type(exc).__name__}"

    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "service": settings.app_name,
        "version": settings.version,
        "environment": settings.environment,
        "database": {"status": db_status, "tables": table_count},
    }
