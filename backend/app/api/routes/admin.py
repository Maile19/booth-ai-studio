import json
import logging
from typing import Any, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.core.config import settings
from app.db.session import get_db, AsyncSessionLocal
from app.api.routes.auth import get_current_admin
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, func, or_, select, update
from app.storage import get_storage
from app.db.models import (
    AiModelLora,
    CuratedReference,
    LoraTrainingJob,
    Project,
    RabPricingConfig,
    ReferenceCategory,
    ReferenceHarvestJob,
    RenderJob,
    User,
)
from app.schemas.reference import (
    HarvestKeywordsRequest,
    HarvestAllStylesRequest,
    IngestUrlsRequest,
    Reference,
    ReferenceUpdate,
)
from app.schemas.lora import LoRATrainCreate, LoRA
from app.schemas.rab import RabConfigUpdate, RabConfig
from app.services.system_monitor import get_system_metrics
from app.services.reference_classifier import (
    FAIL_OPEN_LOG_PREFIX,
    GATEWAY_UNAVAILABLE_LOG_PREFIX,
    NON_BOOTH_LOG_PREFIX,
    NonBoothError,
    classify_reference,
)
from app.services.reference_harvester import store_uploaded_image
from app.services.reference_jobs import run_reference_job
from app.services.reference_utils import enrich_reference

logger = logging.getLogger("booth.admin.references")


def _to_reference(ref: CuratedReference) -> Reference:
    return Reference.model_validate(enrich_reference(ref))


async def _primary_style_slug(db: AsyncSession, slugs: list[str]) -> str | None:
    """Pilih slug style aktif sesuai urutan pemilihan; fallback slug pertama.

    Menjaga urutan dari `category_slugs` yang dikirim klien (frontend mengirim
    daftar terurut), bukan kebetulan urutan baris di DB.
    """
    if not slugs:
        return None
    rows = (
        await db.scalars(
            select(ReferenceCategory.slug).where(
                ReferenceCategory.slug.in_(slugs),
                ReferenceCategory.dimension == "style",
                ReferenceCategory.is_active.is_(True),
            )
        )
    ).all()
    style_slugs = set(rows)
    for slug in slugs:
        if slug in style_slugs:
            return slug
    return slugs[0]

router = APIRouter(prefix="/admin", dependencies=[Depends(get_current_admin)])

@router.get("/references")
async def get_references(
    db: AsyncSession = Depends(get_db),
    status: Optional[str] = Query(default=None, max_length=20),
    style: Optional[str] = Query(default=None, max_length=80),
    category: Optional[str] = Query(default=None, max_length=80),
    q: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    page: Optional[int] = Query(default=None, ge=1),
):
    """Daftar referensi untuk moderasi: filter server-side + paginasi + total akurat.

    Mengembalikan envelope `{items, total, page, page_size, total_pages,
    has_next, has_prev, counts}`. `items` adalah list penuh yang ter-enrich
    (category_slugs parsed, thumbnail fallback, updated_at). `total`
    mengikuti filter aktif; `counts` adalah total global per status dari DB.
    Urutan deterministik (`created_at DESC, id DESC`) agar ingest cepat
    dalam satu detik yang sama tidak duplikat/lompat antar halaman.
    """
    filters: list[Any] = []
    normalized_status = (status or "").strip().lower()
    if normalized_status and normalized_status not in {"semua", "all", "*"}:
        filters.append(CuratedReference.status == normalized_status)

    style_slug = (style or "").strip()
    if style_slug:
        filters.append(
            or_(
                CuratedReference.category_slug == style_slug,
                CuratedReference.primary_style_slug == style_slug,
                CuratedReference.category_slugs.like(f'%"{style_slug}"%'),
            )
        )

    category_slug = (category or "").strip()
    if category_slug:
        filters.append(
            or_(
                CuratedReference.category_slug == category_slug,
                CuratedReference.category_slugs.like(f'%"{category_slug}"%'),
            )
        )

    query_text = (q or "").strip()
    if query_text:
        like = f"%{query_text}%"
        filters.append(
            or_(
                CuratedReference.caption_text.ilike(like),
                CuratedReference.category_slug.ilike(like),
                CuratedReference.category_slugs.ilike(like),
                CuratedReference.style_tags.ilike(like),
                CuratedReference.primary_style_slug.ilike(like),
                CuratedReference.prompt_blueprint.ilike(like),
                CuratedReference.source_url.ilike(like),
                CuratedReference.source_domain.ilike(like),
            )
        )

    page_size = max(1, limit)
    current_page = page if page and page >= 1 else (offset // page_size + 1)
    current_offset = (current_page - 1) * page_size if page else offset

    base_stmt = select(CuratedReference)
    if filters:
        base_stmt = base_stmt.where(*filters)
    total = (
        await db.scalar(select(func.count()).select_from(base_stmt.subquery()))
        or 0
    )
    rows = (
        await db.scalars(
            base_stmt.order_by(
                CuratedReference.created_at.desc(), CuratedReference.id.desc()
            )
            .offset(current_offset)
            .limit(page_size)
        )
    ).all()

    status_rows = (
        await db.execute(
            select(CuratedReference.status, func.count(CuratedReference.id)).group_by(
                CuratedReference.status
            )
        )
    ).all()
    by_status = {str(status_value): int(count) for status_value, count in status_rows}
    counts = {
        "all": int(sum(by_status.values())),
        "pending": int(by_status.get("pending", 0)),
        "approved": int(by_status.get("approved", 0)),
        "rejected": int(by_status.get("rejected", 0)),
    }

    total_pages = (total + page_size - 1) // page_size if total > 0 else 0
    return {
        "items": [_to_reference(row).model_dump(mode="json") for row in rows],
        "total": total,
        "page": current_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": current_page < total_pages,
        "has_prev": current_page > 1 and total_pages > 0,
        "counts": counts,
    }


@router.post(
    "/references/upload",
    status_code=status.HTTP_201_CREATED,
)
async def upload_reference(
    files: list[UploadFile] = File(default=[]),
    file: Optional[UploadFile] = File(default=None),
    auto_approve: bool = Form(default=True),
):
    """Upload satu/lebih gambar ke kanonik, gate booth, proses, klasifikasi.

    Mendukung field `file` tunggal maupun `files` multi-file. `auto_approve`
    dipatuhi ketat: False => pending (meski vision valid), True => keputusan
    vision/quality. Sukses parsial didukung: file booth (sudut apa pun)
    diterima, file non-booth ditolak dengan alasan per-file. Respons mencakup
    record pertama yang berhasil (field referensi di level atas, kompatibel
    klien lama) plus `upload_results` per file.
    """
    uploads: list[UploadFile] = []
    if file is not None:
        uploads.append(file)
    uploads.extend(item for item in files if item is not None)
    if not uploads:
        raise HTTPException(400, "Kirim minimal satu file (field `file` atau `files`)")

    first_error: Exception | None = None
    primary: dict[str, Any] | None = None
    upload_results: list[dict[str, Any]] = []
    for upload in uploads:
        filename = upload.filename or "reference.png"
        content = await upload.read()
        if not content:
            upload_results.append(
                {"filename": filename, "status": "failed", "reason": "file kosong"}
            )
            continue
        try:
            result = await store_uploaded_image(
                content,
                filename,
                auto_approve=auto_approve,
                auto_classify=True,
            )
        except NonBoothError as exc:
            upload_results.append(
                {"filename": filename, "status": "rejected_non_booth", "reason": str(exc)}
            )
            if first_error is None:
                first_error = exc
            continue
        except Exception as exc:  # noqa: BLE001 - validasi gambar aman untuk user
            upload_results.append(
                {"filename": filename, "status": "failed", "reason": str(exc)[:500]}
            )
            if first_error is None:
                first_error = exc
            continue
        kind = result.get("kind")
        item: dict[str, Any] = {
            "filename": filename,
            "status": (
                "created"
                if kind == "created"
                else "fail_open_approved"
                if kind == "fail_open_approved"
                else "pending_unverified"
                if kind == "pending_unverified"
                else "duplicate"
            ),
            "id": result.get("id"),
        }
        if kind in ("pending_unverified", "fail_open_approved") and result.get("warning"):
            item["reason"] = str(result["warning"])[:500]
        upload_results.append(item)
        if primary is None:
            primary = result

    if primary is None:
        reason_lines = "; ".join(
            f"{item['filename']}: {item.get('reason') or item['status']}"
            for item in upload_results
        )
        detail = f"Gambar tidak valid: {reason_lines}" if reason_lines else (
            f"Gambar tidak valid: {first_error or 'tidak ada file'}"
        )
        raise HTTPException(422, detail=detail)

    async with AsyncSessionLocal() as db:
        ref = await db.get(CuratedReference, primary["id"])
        if ref is None:
            raise HTTPException(500, "Referensi hasil upload tidak ditemukan")
        body = _to_reference(ref).model_dump(mode="json")
        body["upload_results"] = upload_results
        return body


@router.patch("/references/{ref_id}", response_model=Reference)
async def update_reference(
    ref_id: str, data: ReferenceUpdate, db: AsyncSession = Depends(get_db)
):
    ref = await db.scalar(select(CuratedReference).where(CuratedReference.id == ref_id))
    if not ref:
        raise HTTPException(status_code=404, detail="Not found")

    updates = data.model_dump(exclude_unset=True)

    if updates.get("category_slugs") is not None:
        slugs = updates["category_slugs"]
        if isinstance(slugs, str):
            slugs = json.loads(slugs) if slugs else []
        if not isinstance(slugs, list):
            raise HTTPException(422, "category_slugs harus array atau JSON string")
        cleaned = [str(slug).strip() for slug in slugs if str(slug).strip()]
        if not cleaned:
            raise HTTPException(422, "category_slugs tidak boleh kosong")
        ref.category_slugs = json.dumps(cleaned)
        if updates.get("category_slug") is None:
            ref.category_slug = await _primary_style_slug(db, cleaned) or cleaned[0]

    if updates.get("category_slug"):
        ref.category_slug = str(updates["category_slug"]).strip()

    for key in ("caption_text", "status", "lighting_profile", "prompt_blueprint"):
        if key in updates and updates[key] is not None:
            setattr(ref, key, updates[key])

    await db.commit()
    await db.refresh(ref)
    return _to_reference(ref)


# Harus terdaftar sebelum DELETE /references/{ref_id} agar "/references/harvest-jobs"
# tidak ditangkap sebagai ref_id="harvest-jobs".
@router.delete("/references/harvest-jobs")
async def delete_finished_harvest_jobs(db: AsyncSession = Depends(get_db)):
    """Hapus manual riwayat job selesai (completed/failed) saja.

    Baris aktif (queued/running) tidak pernah disentuh. Mengembalikan
    jumlah baris yang dihapus.
    """
    deleted = (
        await db.execute(
            delete(ReferenceHarvestJob).where(
                ReferenceHarvestJob.status.in_(("completed", "failed"))
            )
        )
    ).rowcount
    await db.commit()
    logger.info("cleanup manual: %d job selesai dihapus", int(deleted or 0))
    return {"deleted": int(deleted or 0)}


@router.delete("/references/{ref_id}")
async def delete_reference(ref_id: str, db: AsyncSession = Depends(get_db)):
    ref = await db.scalar(select(CuratedReference).where(CuratedReference.id == ref_id))
    if not ref:
        raise HTTPException(status_code=404, detail="Not found")

    storage = get_storage()
    own_keys = {
        key
        for key in (storage.key_from_url(url) for url in (ref.image_url, ref.thumbnail_url))
        if key
    }
    other_rows = (
        await db.execute(
            select(CuratedReference.image_url, CuratedReference.thumbnail_url).where(
                CuratedReference.id != ref_id
            )
        )
    ).all()
    used_keys = {
        key
        for image_url, thumbnail_url in other_rows
        for key in (storage.key_from_url(image_url), storage.key_from_url(thumbnail_url))
        if key
    }
    removable_keys = [key for key in own_keys if key not in used_keys]

    await db.execute(
        update(Project).where(Project.reference_id == ref_id).values(reference_id=None)
    )
    await db.delete(ref)
    await db.commit()

    for key in removable_keys:
        try:
            await storage.delete(key)
        except Exception as exc:
            logger.warning("gagal menghapus file referensi %s: %s", key, exc)
    return {"ok": True}

# LoRA
@router.get("/loras", response_model=List[LoRA])
async def get_loras(db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(AiModelLora))).all()

@router.post("/loras/train", response_model=LoRA)
async def train_lora(data: LoRATrainCreate, db: AsyncSession = Depends(get_db)):
    lora = AiModelLora(
        name=data.name,
        category_slug=data.category_slug,
        base_model=data.base_model,
        trigger_word=data.trigger_word,
        training_status="ready" # Mocked to ready immediately for testing
    )
    db.add(lora)
    await db.commit()
    await db.refresh(lora)
    return lora

@router.patch("/loras/{lora_id}", response_model=LoRA)
async def toggle_lora(lora_id: str, is_active: bool, db: AsyncSession = Depends(get_db)):
    lora = await db.scalar(select(AiModelLora).where(AiModelLora.id == lora_id))
    if not lora:
        raise HTTPException(status_code=404, detail="Not found")
    lora.is_active = is_active
    await db.commit()
    await db.refresh(lora)
    return lora

# RAB
@router.get("/rab-config", response_model=RabConfig)
async def get_rab(db: AsyncSession = Depends(get_db)):
    configs = (await db.scalars(select(RabPricingConfig))).all()
    return {"pricing": {c.item_key: float(c.price_per_unit) for c in configs}}

@router.put("/rab-config")
async def update_rab(data: RabConfigUpdate, db: AsyncSession = Depends(get_db)):
    for key, val in data.pricing.items():
        conf = await db.scalar(select(RabPricingConfig).where(RabPricingConfig.item_key == key))
        if conf:
            conf.price_per_unit = int(val)
        else:
            new_conf = RabPricingConfig(item_key=key, label=key, unit="unit", price_per_unit=int(val))
            db.add(new_conf)
    await db.commit()
    return {"ok": True}

@router.get("/system-monitor")
async def get_system_monitor(db: AsyncSession = Depends(get_db)):
    metrics = get_system_metrics()
    
    users_result = await db.scalar(select(func.count(User.id)))
    projects_result = await db.scalar(select(func.count(Project.id)))
    render_jobs_result = await db.scalar(select(func.count(RenderJob.id)))
    lora_jobs_result = await db.scalar(select(func.count(LoraTrainingJob.id)))
    
    return {
        "system": metrics,
        "database": {
            "users": users_result if users_result is not None else 0,
            "projects": projects_result if projects_result is not None else 0,
            "render_jobs": render_jobs_result if render_jobs_result is not None else 0,
            "lora_jobs": lora_jobs_result if lora_jobs_result is not None else 0
        },
        "integrations": {
            "muse_image_render": (
                "live"
                if (getattr(settings, "model_api_key", "") or "").strip()
                else "unconfigured"
            ),
            "bg_removal": "replicate-server" if settings.bg_removal_server_enabled else "client-side",
            "lora_training": "mock",
            "storage": "local"
        }
    }

@router.get("/lora-jobs", response_model=List[dict])
async def get_lora_jobs(db: AsyncSession = Depends(get_db)):
    result = await db.scalars(select(LoraTrainingJob).order_by(LoraTrainingJob.created_at.desc()))
    jobs = result.all()
    return [
        {
            "id": j.id,
            "lora_id": j.lora_id,
            "name": j.name,
            "trigger_word": j.trigger_word,
            "status": j.status,
            "provider": j.provider,
            "fallback_reason": j.fallback_reason,
            "artifact_url": j.artifact_url,
            "created_at": j.created_at.isoformat() if j.created_at else None
        }
        for j in jobs
    ]

@router.post("/lora-jobs")
async def create_lora_job(data: dict, db: AsyncSession = Depends(get_db)):
    job = LoraTrainingJob(
        name=data["name"],
        trigger_word=data["trigger_word"],
        dataset_url=data.get("dataset_url"),
        status="queued"
    )
    db.add(job)
    await db.commit()
    return {"id": job.id, "status": "queued"}

@router.patch("/lora-jobs/{job_id}/activate")
async def activate_lora_job(job_id: str, db: AsyncSession = Depends(get_db)):
    job = await db.scalar(select(LoraTrainingJob).where(LoraTrainingJob.id == job_id))
    if not job or job.status != "succeeded":
        raise HTTPException(status_code=400, detail="Job not found or not succeeded")
    
    lora = AiModelLora(
        name=job.name,
        category_slug="custom",
        trigger_word=job.trigger_word,
        weights_url=job.artifact_url,
        is_active=True
    )
    db.add(lora)
    await db.commit()
    return {"ok": True}


# System Monitor
# (Redundant declaration removed)


def _job_to_dict(job: ReferenceHarvestJob) -> dict[str, Any]:
    error_log = job.error_log or ""
    return {
        "id": job.id,
        "type": job.type,
        "status": job.status,
        "processed_count": job.processed_count,
        "approved_count": job.approved_count,
        "pending_count": job.pending_count,
        "rejected_count": job.rejected_count,
        # Penolakan gate booth (non-booth) dari marker (aditif, aman).
        "rejected_non_booth": error_log.count(NON_BOOTH_LOG_PREFIX),
        # Gangguan gateway (retryable) dari marker terpisah — bukan non-booth.
        "gateway_unavailable": error_log.count(GATEWAY_UNAVAILABLE_LOG_PREFIX),
        # Admisi fail-open (info, bukan error) dari marker terpisah.
        "fail_open_count": error_log.count(FAIL_OPEN_LOG_PREFIX),
        "duplicate_count": job.duplicate_count,
        "failed_count": job.failed_count,
        "error_log": job.error_log,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


@router.post("/references/harvest-keywords")
async def harvest_keywords(
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    payload: HarvestKeywordsRequest | None = None,
):
    """Mulai job harvest keyword nyata (DDGS -> WebP/dHash -> Vision -> DB)."""
    if payload is None:
        raise HTTPException(422, "Body wajib berisi `keywords`")
    job = ReferenceHarvestJob(type="keyword", status="queued")
    db.add(job)
    await db.commit()
    await db.refresh(job)
    background.add_task(run_reference_job, job.id, "keyword", payload.model_dump())
    return {"job_id": job.id, "status": "queued", "type": "keyword"}


@router.post("/references/harvest-all-styles")
async def harvest_all_styles(
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    payload: HarvestAllStylesRequest | None = None,
):
    """Mulai job semua style aktif; payload opsional agar klien lama tetap valid."""
    if payload is None:
        payload = HarvestAllStylesRequest()
    job = ReferenceHarvestJob(type="all_styles", status="queued")
    db.add(job)
    await db.commit()
    await db.refresh(job)
    background.add_task(
        run_reference_job,
        job.id,
        "all_styles",
        {
            "max_per_style": payload.max_per_style,
            "auto_approve": payload.auto_approve,
        },
    )
    return {"job_id": job.id, "status": "queued", "type": "all_styles"}


@router.post("/references/ingest-urls")
async def ingest_urls(
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    payload: IngestUrlsRequest | None = None,
):
    """Ingest batch URL gambar; unduh/proses/klasifikasi di background job."""
    if payload is None:
        raise HTTPException(422, "Body wajib berisi `urls`")
    job = ReferenceHarvestJob(type="url_ingest", status="queued")
    db.add(job)
    await db.commit()
    await db.refresh(job)
    background.add_task(
        run_reference_job,
        job.id,
        "url_ingest",
        payload.model_dump(),
    )
    return {"job_id": job.id, "status": "queued", "type": "url_ingest"}


@router.post("/references/{ref_id}/reclassify", response_model=Reference)
async def reclassify_reference(ref_id: str, db: AsyncSession = Depends(get_db)):
    """Jalankan classifier Vision nyata dan perbarui metadata referensi.

    Tidak lagi hardcode `approved`: status ditentukan hasil validasi booth dan
    quality_score. Mengembalikan record ter-update (200), atau 422 bila gateway
    Vision/gambar tidak tersedia.
    """
    ref = await db.scalar(select(CuratedReference).where(CuratedReference.id == ref_id))
    if not ref:
        raise HTTPException(status_code=404, detail="Not found")

    result = await classify_reference(ref_id, db)
    if result is None:
        raise HTTPException(
            status_code=422,
            detail="Klasifikasi tidak dapat diselesaikan (gambar atau gateway Vision tidak tersedia)",
        )

    await db.refresh(ref)
    return _to_reference(ref)


@router.get("/references/harvest-jobs")
async def get_harvest_jobs(db: AsyncSession = Depends(get_db)):
    result = await db.scalars(
        select(ReferenceHarvestJob).order_by(ReferenceHarvestJob.created_at.desc())
    )
    return [_job_to_dict(job) for job in result.all()]


@router.get("/references/harvest-jobs/{job_id}")
async def get_harvest_job(job_id: str, db: AsyncSession = Depends(get_db)):
    job = await db.scalar(
        select(ReferenceHarvestJob).where(ReferenceHarvestJob.id == job_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Not found")
    return _job_to_dict(job)
