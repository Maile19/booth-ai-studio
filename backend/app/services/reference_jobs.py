"""Runner async untuk job harvest referensi.

Setiap job punya sesi DB fresh per tahap (`_update_job`, `_bump`, query style)
tidak memakai sesi request; endpoint hanya menulis baris job lalu mendelegasikan
ke `run_reference_job` via BackgroundTasks. Status: queued -> running ->
completed/failed. Counter diincrement per kandidat dan error ringkas di simpan
di `error_log` bila ada kegagalan.
"""
from __future__ import annotations

import logging
import traceback
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select

from app.db.models import ReferenceCategory, ReferenceHarvestJob
from app.db.session import AsyncSessionLocal
from app.services import reference_harvester
from app.services.booth_policy import PRECISION_STYLE_QUERIES

logger = logging.getLogger("booth.reference_jobs")

# Baris yatim (queued/running saat restart) ditandai gagal saat startup.
INTERRUPT_ERROR = "Job interrupted: backend service restarted while job was in progress."
# Batas retensi job selesai di tabel; sisanya di-prune otomatis.
FINISHED_JOB_RETENTION = 50
# Batas error_log selaras dengan _bump / penanda kegagalan job.
_ERROR_LOG_LIMIT = 4000


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def reconcile_orphaned_jobs() -> int:
    """Tandai job yatim (queued/running) menjadi failed saat startup.

    Mengembalikan jumlah job yang direkonsiliasi. Aman dipanggil saat boot:
    fail-safe dengan log, tidak boleh menggagalkan startup aplikasi.
    """
    async with AsyncSessionLocal() as db:
        orphaned = (
            await db.scalars(
                select(ReferenceHarvestJob).where(
                    ReferenceHarvestJob.status.in_(("queued", "running"))
                )
            )
        ).all()
        for job in orphaned:
            job.status = "failed"
            job.updated_at = _utc_now_naive()
            prefix = job.error_log or ""
            job.error_log = (prefix + f"\n- {INTERRUPT_ERROR}")[-_ERROR_LOG_LIMIT:]
        if orphaned:
            await db.commit()
            logger.warning(
                "rekonsiliasi startup: %d job yatim ditandai failed", len(orphaned)
            )
        return len(orphaned)


async def prune_finished_jobs(limit: int = FINISHED_JOB_RETENTION) -> int:
    """Hapus job selesai tertua di luar `limit` terakhir (completed/failed saja).

    Baris aktif (queued/running) tidak pernah diprune. Mengembalikan jumlah
    baris yang dihapus.
    """
    async with AsyncSessionLocal() as db:
        keep_ids = (
            await db.scalars(
                select(ReferenceHarvestJob.id)
                .where(ReferenceHarvestJob.status.in_(("completed", "failed")))
                .order_by(ReferenceHarvestJob.created_at.desc(), ReferenceHarvestJob.id.desc())
                .limit(limit)
            )
        ).all()
        stmt = delete(ReferenceHarvestJob).where(
            ReferenceHarvestJob.status.in_(("completed", "failed")),
            ReferenceHarvestJob.id.notin_(set(keep_ids)),
        ) if keep_ids else None
        deleted = 0
        if stmt is not None:
            result = await db.execute(stmt)
            deleted = int(result.rowcount or 0)
            await db.commit()
        if deleted:
            logger.info(
                "prune retensi job selesai: %d baris dihapus (menyiapkan %d terakhir)",
                deleted,
                limit,
            )
        return deleted


async def _update_job(job_id: str, **values: Any) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(ReferenceHarvestJob, job_id)
        if job is None:
            logger.warning("job %s tidak ditemukan saat update", job_id)
            return
        for key, value in values.items():
            setattr(job, key, value)
        await db.commit()


async def _bump(
    job_id: str,
    kind: str | None,
    status: str | None,
    error: str | None = None,
) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(ReferenceHarvestJob, job_id)
        if job is None:
            return
        job.processed_count = int(job.processed_count or 0) + 1
        # Kind penolakan kebijakan (rejected_non_front_view / rejected_non_booth)
        # sengaja hanya menaikkan processed + mencatat marker error_log; jumlah
        # terpisah dihitung admin dari marker (kontrak kolom tidak berubah).
        if kind == "duplicate":
            job.duplicate_count = int(job.duplicate_count or 0) + 1
        elif kind == "failed":
            job.failed_count = int(job.failed_count or 0) + 1
        elif status == "approved":
            job.approved_count = int(job.approved_count or 0) + 1
        elif status == "pending":
            job.pending_count = int(job.pending_count or 0) + 1
        elif status == "rejected":
            job.rejected_count = int(job.rejected_count or 0) + 1
        if error:
            prefix = job.error_log or ""
            job.error_log = (prefix + f"\n- {error}")[-4000:]
        await db.commit()


def _candidate_callback(job_id: str):
    async def _callback(result: dict[str, Any]) -> None:
        try:
            await _bump(
                job_id,
                result.get("kind"),
                result.get("status"),
                result.get("error"),
            )
        except Exception:  # noqa: BLE001 - counter tidak boleh gagal job
            logger.exception("gagal memperbarui counter job %s", job_id)

    return _callback


async def run_reference_job(
    job_id: str,
    kind: str,
    payload: dict[str, Any],
) -> None:
    """Eksekusi satu job. Dipanggil dari BackgroundTasks; buka sesi fresh."""
    await _update_job(job_id, status="running")
    try:
        if kind == "all_styles":
            max_per_style = max(1, int(payload.get("max_per_style") or 4))
            auto_approve = bool(payload.get("auto_approve", True))
            async with AsyncSessionLocal() as db:
                styles = (
                    await db.scalars(
                        select(ReferenceCategory)
                        .where(
                            ReferenceCategory.dimension == "style",
                            ReferenceCategory.is_active.is_(True),
                        )
                        .order_by(ReferenceCategory.sort_order)
                    )
                ).all()
            if not styles:
                raise RuntimeError("tidak ada style aktif di taxonomy reference_categories")
            for style in styles:
                # Query presisi SSOT (konteks booth + elevasi) diutamakan;
                # fallback nama/slug lama (normalisasi booth diharvest_by_keyword).
                keyword = PRECISION_STYLE_QUERIES.get(style.slug) or style.name or style.slug
                logger.info("harvest all_styles style=%s max=%s", style.slug, max_per_style)
                await reference_harvester.harvest_by_keyword(
                    keyword,
                    max_per_style,
                    auto_approve=auto_approve,
                    auto_classify=True,
                    on_candidate=_candidate_callback(job_id),
                )
        elif kind == "keyword":
            max_per_keyword = max(1, int(payload.get("max_per_keyword") or 8))
            auto_approve = bool(payload.get("auto_approve", True))
            style_hint = payload.get("style_hint") or None
            for keyword in payload.get("keywords", []):
                logger.info("harvest keyword=%r max=%s", keyword, max_per_keyword)
                await reference_harvester.harvest_by_keyword(
                    str(keyword),
                    max_per_keyword,
                    auto_approve=auto_approve,
                    auto_classify=True,
                    style_hint=style_hint,
                    on_candidate=_candidate_callback(job_id),
                )
        elif kind == "url_ingest":
            auto_approve = bool(payload.get("auto_approve", True))
            for url in payload.get("urls", []):
                logger.info("ingest url=%s", url)
                await reference_harvester.ingest_url(
                    str(url),
                    auto_approve=auto_approve,
                    auto_classify=True,
                    on_candidate=_candidate_callback(job_id),
                )
        else:
            raise RuntimeError(f"jenis job tidak dikenal: {kind}")

        await _update_job(job_id, status="completed")
        logger.info("job %s (%s) selesai", job_id, kind)
    except Exception:  # noqa: BLE001 - job gagal harus terekam, bukan crash worker
        logger.exception("job %s (%s) gagal", job_id, kind)
        await _update_job(
            job_id,
            status="failed",
            error_log=(traceback.format_exc() or "unknown error")[-4000:],
        )
    # Retensi: jaga tabel tetap kecil; kegagalan prune tidak boleh gagal job.
    try:
        await prune_finished_jobs()
    except Exception:  # noqa: BLE001
        logger.exception("prune retensi job selesai gagal untuk job %s", job_id)