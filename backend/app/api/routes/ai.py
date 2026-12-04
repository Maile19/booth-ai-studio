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
from app.services.ai_renderer import RenderResult, get_render_adapter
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

    enhancer = get_prompt_enhancer()
    result = await enhancer.enhance(
        payload.prompt_raw, payload.lighting_preset, context=context
    )

    if result.fallback_reason:
        logger.warning(
            "Enhance prompt fallback | provider=%s | project=%s | reason=%s",
            result.provider, payload.project_id, result.fallback_reason,
        )
    else:
        logger.info(
            "Enhance prompt ok | provider=%s | mode=%s | project=%s",
            result.provider, result.mode, payload.project_id,
        )

    return PromptEnhanceResponse(
        prompt_enhanced=result.prompt_enhanced,
        negative_prompt=result.negative_prompt,
        mode=result.mode,
        provider=result.provider,
        fallback_reason=result.fallback_reason,
        context_brief=result.context_brief or None,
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
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> RenderAcceptedResponse:
    project = await db.get(Project, project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    composite_bytes = await composite.read()
    mask_bytes = await protection_mask.read() if protection_mask else None
    layout_bytes = await layout_guide.read() if layout_guide else None

    # Save initial input maps to storage
    storage = get_storage()
    job_id = str(uuid.uuid4())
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
        prompt_hermes_enhanced=prompt_enhanced,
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
        prompt_enhanced=prompt_enhanced,
        lighting_preset=lighting_preset,
        strictness_level=strictness_level,
    )

    return RenderAcceptedResponse(job_id=job.id, status="queued", mode="mock")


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
