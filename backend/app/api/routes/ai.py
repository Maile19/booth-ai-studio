from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import Project, RenderJob, User
from app.db.session import AsyncSessionLocal, get_db
from app.schemas.ai import PromptEnhanceRequest, PromptEnhanceResponse, RenderAcceptedResponse, RenderJobRead
from app.services.ai_enhancer import build_design_context, get_prompt_enhancer
from app.services.ai_renderer import RenderResult, get_render_adapter, get_render_status
from dataclasses import replace

from app.services.ai_enhancer import merge_enhanced_prompt
from app.services.spatial_prompt_compiler import compile_spatial_prompt, normalize_preservation
from app.storage import get_storage

logger = logging.getLogger("booth.ai_routes")

router = APIRouter(prefix="", tags=["ai"])


@router.post("/ai/enhance-prompt", response_model=PromptEnhanceResponse)
async def enhance_prompt(
    payload: PromptEnhanceRequest,
    db: AsyncSession = Depends(get_db),
) -> PromptEnhanceResponse:
    context = await build_design_context(db, payload.project_id) if payload.project_id else None
    if payload.project_id and context is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    # Spatial Prompt Compiler: base ground truth dari DB (reference DNA, manifest
    # 2D, lighting sliders, strict preservation) sebelum refinement LLM opsional.
    compiled = None
    if payload.project_id:
        try:
            compiled = await compile_spatial_prompt(
                db,
                payload.project_id,
                reference_id=payload.reference_id,
                user_prompt=payload.prompt_raw,
                lighting_preset=payload.lighting_preset,
                lighting_intensity=payload.lighting_intensity,
                lighting_warmth=payload.lighting_warmth,
                lighting_ambience=payload.lighting_ambience,
                strict_preservation=payload.strict_preservation,
            )
        except Exception:  # noqa: BLE001 - jangan rock-down endpoint enhance
            logger.exception(
                "Spatial compiler gagal | project=%s | melanjutkan tanpa base spatial",
                payload.project_id,
            )
            compiled = None

    effective_preset = (
        payload.lighting_preset
        or (context.lighting_preset if context else None)
        or "expo_bright"
    )
    enhancer = get_prompt_enhancer()
    result = await enhancer.enhance(
        payload.prompt_raw,
        effective_preset,
        context=context,
        base_prompt=compiled.context_block if compiled else None,
    )

    # Route-level merge guard: enhancer (LLM atau stub) boleh meringkas dan
    # menghapus blok ground truth (reference DNA + manifest spatial + lighting +
    # strict preservation) maupun subjek klien. `merge_enhanced_prompt` memastikan
    # keduanya selalu hadir apa adanya di output final — "user edits are NEVER
    # discarded".
    base_prompt = compiled.context_block if compiled else None
    merged_prompt = merge_enhanced_prompt(
        result.prompt_enhanced,
        base_prompt=base_prompt,
        subject=payload.prompt_raw,
        extra_prompt=None,
    )
    if merged_prompt != result.prompt_enhanced:
        result = replace(result, prompt_enhanced=merged_prompt)

    if result.fallback_reason:
        logger.warning(
            "Enhance prompt fallback | provider=%s | project=%s | reason=%s",
            result.provider, payload.project_id, result.fallback_reason,
        )
    else:
        logger.info(
            "Enhance prompt ok | provider=%s | mode=%s | project=%s | zones=%s",
            result.provider, result.mode, payload.project_id,
            ",".join(compiled.zones_used) if compiled else "none",
        )

    return PromptEnhanceResponse(
        prompt_enhanced=result.prompt_enhanced,
        negative_prompt=result.negative_prompt,
        mode=result.mode,
        provider=result.provider,
        fallback_reason=result.fallback_reason,
        context_brief=result.context_brief or None,
        compiled_summary=compiled.compiled_summary if compiled else None,
        zones_used=list(compiled.zones_used) if compiled else [],
        reference_applied=compiled.reference_applied if compiled else False,
    )


async def _process_render_job(
    job_id: str,
    composite_bytes: bytes,
    mask_bytes: bytes | None,
    layout_bytes: bytes | None,
    prompt_raw: str,
    prompt_enhanced: str | None,
    lighting_preset: str,
    strictness_level: float,
):
    async with AsyncSessionLocal() as db:
        job = await db.get(RenderJob, job_id)
        if not job:
            return

        job.status = "processing"
        await db.commit()

        try:
            adapter = get_render_adapter()
            result: RenderResult = await adapter.render(
                composite_bytes=composite_bytes,
                mask_bytes=mask_bytes,
                layout_bytes=layout_bytes,
                prompt_raw=prompt_raw,
                prompt_enhanced=prompt_enhanced,
                lighting_preset=lighting_preset,
                strictness_level=strictness_level,
                job_id=job_id,
            )
            job.status = "done"
            job.output_png_url = result.output_png_url
            job.provider = result.provider
            job.fallback_reason = result.fallback_reason
            job.render_time_ms = result.render_time_ms

            if result.fallback_reason:
                logger.warning(
                    "Render job selesai dengan fallback | job=%s | provider=%s | reason=%s",
                    job_id, result.provider, result.fallback_reason,
                )
            else:
                logger.info(
                    "Render job selesai | job=%s | provider=%s | mode=%s | %dms",
                    job_id, result.provider, result.mode, result.render_time_ms,
                )
        except Exception as exc:
            job.status = "failed"
            job.error_message = f"Render error: {type(exc).__name__}: {exc}"
            job.provider = "error"
            logger.exception("Render job gagal | job=%s", job_id)

        await db.commit()


@router.post(
    "/projects/{project_id}/render",
    response_model=RenderAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_render(
    project_id: str,
    background_tasks: BackgroundTasks,
    composite: UploadFile = File(...),
    protection_mask: UploadFile | None = File(None),
    layout_guide: UploadFile | None = File(None),
    prompt_raw: str = Form(...),
    prompt_enhanced: str | None = Form(None),
    strictness_level: float = Form(0.85),
    lighting_preset: str = Form("expo_bright"),
    lora_id: str | None = Form(None),
    # Overrides Spatial Prompt Compiler (tahap 4 final).
    reference_id: str | None = Form(None, max_length=36),
    lighting_intensity: float | None = Form(None, ge=0.0, le=2.0),
    lighting_warmth: float | None = Form(None, ge=0.0, le=1.0),
    lighting_ambience: float | None = Form(None, ge=0.0, le=1.0),
    strict_preservation: float | None = Form(None, ge=0.0, le=100.0),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RenderAcceptedResponse:
    project = await db.get(Project, project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    render_mode = get_render_status()["provider"]
    if render_mode == "unconfigured":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Render belum dikonfigurasi (MODEL_API_KEY kosong).",
        )

    composite_bytes = await composite.read()
    mask_bytes = await protection_mask.read() if protection_mask else None
    layout_bytes = await layout_guide.read() if layout_guide else None

    # Normalisasi preservation: client boleh mengirim 0-100 atau fraksi 0-1.
    # strictness_level yang dikirim ke provider selalu 0-1 agar kontrak Replicate
    # dan watermark mock tidak berubah.
    if strict_preservation is None:
        strict_preservation = round(float(strictness_level) * 100.0, 4)
    strict_pct = normalize_preservation(strict_preservation, default=85)
    strictness_level = round(strict_pct / 100.0, 4)

    # Spatial Prompt Compiler: prompt final menggabungkan reference DNA, manifest
    # posisi/nilai fisik kanvas, lighting slider, dan strict preservation. Teks
    # klien (prompt_raw + prompt_enhanced) selalu disisipkan verbatim.
    job_id = str(uuid.uuid4())
    prompt_for_render = (prompt_enhanced or "").strip()
    try:
        compiled = await compile_spatial_prompt(
            db,
            project_id,
            reference_id=reference_id or project.reference_id,
            user_prompt=prompt_raw,
            client_refined_prompt=prompt_for_render or None,
            lighting_preset=lighting_preset,
            lighting_intensity=lighting_intensity,
            lighting_warmth=lighting_warmth,
            lighting_ambience=lighting_ambience,
            strict_preservation=strict_pct,
        )
        prompt_for_render = compiled.prompt
        logger.info(
            "Spatial compile ok | project=%s | job=%s | placements=%d | zones=%s | ref=%s",
            project_id,
            job_id,
            compiled.placement_count,
            ",".join(compiled.zones_used) or "none",
            compiled.reference_id or "none",
        )
    except Exception:  # noqa: BLE001 - jangan rock-down endpoint render
        logger.exception(
            "Spatial compiler gagal di render | project=%s | memakai prompt klien",
            project_id,
        )
        prompt_for_render = prompt_for_render or prompt_raw

    # Save initial input maps to storage
    storage = get_storage()
    comp_key = f"renders/{job_id}/composite.png"
    comp_url = await storage.save(comp_key, composite_bytes, "image/png")

    mask_url = None
    if mask_bytes:
        mask_key = f"renders/{job_id}/mask.png"
        mask_url = await storage.save(mask_key, mask_bytes, "image/png")

    layout_url = None
    if layout_bytes:
        layout_key = f"renders/{job_id}/layout.png"
        layout_url = await storage.save(layout_key, layout_bytes, "image/png")

    job = RenderJob(
        id=job_id,
        project_id=project.id,
        prompt_raw=prompt_raw,
        prompt_hermes_enhanced=prompt_for_render,
        lora_id=lora_id,
        strictness_level=strictness_level,
        composite_url=comp_url,
        mask_url=mask_url,
        depth_url=layout_url,
        status="queued",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    background_tasks.add_task(
        _process_render_job,
        job_id=job.id,
        composite_bytes=composite_bytes,
        mask_bytes=mask_bytes,
        layout_bytes=layout_bytes,
        prompt_raw=prompt_raw,
        prompt_enhanced=prompt_for_render,
        lighting_preset=lighting_preset,
        strictness_level=strictness_level,
    )

    return RenderAcceptedResponse(job_id=job.id, status="queued", mode=render_mode)


@router.get("/ai/render-status")
async def render_status(user: User = Depends(get_current_user)) -> dict:
    """Status provider render aktif (tanpa secret) untuk badge frontend."""
    return get_render_status()


@router.get("/render-jobs/{job_id}", response_model=RenderJobRead)
async def get_render_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RenderJobRead:
    job = await db.get(RenderJob, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Render job tidak ditemukan")

    project = await db.get(Project, job.project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Render job tidak ditemukan")

    return RenderJobRead(
        id=job.id,
        project_id=job.project_id,
        prompt_raw=job.prompt_raw,
        prompt_hermes_enhanced=job.prompt_hermes_enhanced,
        lora_id=job.lora_id,
        strictness_level=job.strictness_level,
        composite_url=job.composite_url,
        mask_url=job.mask_url,
        depth_url=job.depth_url,
        status=job.status,
        output_png_url=job.output_png_url,
        error_message=job.error_message,
        provider=job.provider or "mock",
        fallback_reason=job.fallback_reason,
        render_time_ms=job.render_time_ms,
        created_at=job.created_at,
        mode=job.provider or "mock",
    )


@router.get("/projects/{project_id}/render-jobs", response_model=list[RenderJobRead])
async def list_project_render_jobs(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[RenderJobRead]:
    project = await db.get(Project, project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    result = await db.execute(
        select(RenderJob)
        .where(RenderJob.project_id == project_id)
        .order_by(RenderJob.created_at.desc())
        .limit(20)
    )
    jobs = result.scalars().all()
    return [
        RenderJobRead(
            id=j.id,
            project_id=j.project_id,
            prompt_raw=j.prompt_raw,
            prompt_hermes_enhanced=j.prompt_hermes_enhanced,
            lora_id=j.lora_id,
            strictness_level=j.strictness_level,
            composite_url=j.composite_url,
            mask_url=j.mask_url,
            depth_url=j.depth_url,
            status=j.status,
            output_png_url=j.output_png_url,
            error_message=j.error_message,
            provider=j.provider or "mock",
            fallback_reason=j.fallback_reason,
            render_time_ms=j.render_time_ms,
            created_at=j.created_at,
            mode=j.provider or "mock",
        )
        for j in jobs
    ]
