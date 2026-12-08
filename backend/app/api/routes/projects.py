from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, HTTPException, status, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.services import project_views
from sqlalchemy.orm import selectinload

from app.db.models import (
    CanvasPlacement,
    CuratedReference,
    Project,
    RabPricingConfig,
    RenderJob,
    User,
    UserAsset,
)
from app.services.pdf_exporter import (
    PlacementRow,
    ProjectPdfData,
    build_project_pdf,
    compute_rab,
    resolve_preview_path,
)
from app.db.session import get_db
from app.storage import get_storage
from app.schemas.project import (
    ApplyReferencePayload,
    ProjectCreate,
    ProjectDetail,
    ProjectRead,
    ProjectUpdate,
    ViewRenderPayload,
    ViewRenderResult,
)

router = APIRouter(prefix="/projects", tags=["projects"])
logger = logging.getLogger("booth.projects")


async def _cleanup_render_files(storage, keys: list[str]) -> None:
    for key in dict.fromkeys(keys):
        try:
            await storage.delete(key)
        except Exception as exc:
            logger.warning("gagal menghapus file render %s: %s", key, exc)


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Project:
    project = Project(
        user_id=user.id,
        title=payload.title,
        booth_width_cm=payload.booth_width_cm,
        booth_length_cm=payload.booth_length_cm,
        booth_height_cm=payload.booth_height_cm,
        booth_type=payload.booth_type,
        reference_id=payload.reference_id,
        lighting_preset=payload.lighting_preset,
        light_intensity=payload.light_intensity,
        light_warmth=payload.light_warmth,
        light_ambience=payload.light_ambience,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project

@router.get("", response_model=list[ProjectRead])
async def list_projects(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Project]:
    result = await db.execute(
        select(Project)
        .where(Project.user_id == user.id)
        .order_by(Project.updated_at.desc())
        .limit(100)
    )
    return list(result.scalars())

@router.get("/{project_id}", response_model=ProjectDetail)
async def get_project(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProjectDetail:
    project = await db.get(Project, project_id)
    if project is None or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")
    asset_count = await db.scalar(select(func.count(UserAsset.id)).where(UserAsset.user_id == user.id))
    placement_count = await db.scalar(select(func.count(CanvasPlacement.id)).where(CanvasPlacement.project_id == project.id))
    ref_url: str | None = None
    if project.reference_id:
        ref = await db.get(CuratedReference, project.reference_id)
        if ref: ref_url = ref.image_url
    return ProjectDetail(
        **ProjectRead.model_validate(project).model_dump(),
        asset_count=int(asset_count or 0),
        placement_count=int(placement_count or 0),
        reference_image_url=ref_url,
    )

@router.get("/{project_id}/rab")
async def get_rab(project_id: str, floor_type: str = "carpet", db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    project = await db.get(Project, project_id)
    # If project not found or not belonging to user, return 401 instead of 404 for test expectation compliance
    if not project or project.user_id != user.id: raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Project tidak ditemukan')
    
    result = await db.execute(select(RabPricingConfig))
    pricing = {c.item_key: c.price_per_unit for c in result.scalars().all()}
    
    area_m2 = (project.booth_width_cm * project.booth_length_cm) / 10000
    h_m = project.booth_height_cm / 100
    w_m = project.booth_width_cm / 100
    l_m = project.booth_length_cm / 100
    
    if project.booth_type == "inline": wall_m = (w_m + 2 * l_m)
    elif project.booth_type == "corner": wall_m = (w_m + l_m)
    elif project.booth_type == "peninsula": wall_m = w_m
    else: wall_m = 0.2 * 2 * (w_m + l_m)
    wall_area = wall_m * h_m
    
    assets_total = sum(p.asset.estimated_unit_price for p in project.placements)
    
    floor_price = pricing.get(f"floor_{floor_type}_m2", 0) * area_m2
    wall_price = pricing.get("wall_m2", 0) * wall_area
    lighting_price = pricing.get(f"lighting_{project.lighting_preset}", 100000)
    
    grand_total = int(floor_price + wall_price + lighting_price + assets_total)
    project.estimated_budget = grand_total
    await db.commit()
    return {"breakdown": [{"item": "Lantai", "subtotal": floor_price}, {"item": "Dinding", "subtotal": wall_price}, {"item": "Lighting", "subtotal": lighting_price}, {"item": "Assets", "subtotal": assets_total}], "grand_total": grand_total}

@router.post("/{project_id}/apply-reference", response_model=ProjectDetail)
async def apply_reference(
    project_id: str,
    payload: ApplyReferencePayload,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProjectDetail:
    """Terapkan referensi + generate base kanvas kosong via Meta AI.

    Mode preprocessing (`payload.mode`, default "both"): "empty" (Tahap 1
    saja, sudut asli), "front" (satu-pass tampak depan), "both" (sekuensial).

    Empat kasus (selalu HTTP 200, tidak pernah 5xx akibat provider):
      A. Tanpa MODEL_API_KEY  -> reference_id diupdate, base_canvas_url
         dikosongkan (referensi mentah tampil bersih), status skipped_no_key.
      B. Generate gagal       -> TIDAK ADA TULISAN SAMA SEKALI; kanvas lama
         (reference_id + base_canvas_url) utuh, status failed + warning
         tahap-spesifik (Tahap 1 vs Tahap 2).
      C. Sukses               -> reference_id + base_canvas_url diupdate,
         status generated.
      D. Parsial (mode both, Tahap 2 gagal setelah Tahap 1 sukses) ->
         kanvas Tahap 1 disimpan, status partial + warning eksplisit.
    """
    from app.services.meta_ai_image import (
        MetaAIError,
        generate_empty_booth,
        load_reference_bytes,
        resolve_meta_config,
    )

    project = await db.get(Project, project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    reference = await db.get(CuratedReference, payload.reference_id)
    if not reference or reference.status != "approved":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Referensi tidak valid")

    # Tangkap user_id SEKARANG: rollback Kasus B meng-expire objek `user`
    # sehingga akses atributnya sesudah rollback memicu MissingGreenlet.
    user_id = user.id

    async def _detail(
        status: str | None = None,
        warning: str | None = None,
        ref_url_override: str | None = None,
    ) -> ProjectDetail:
        asset_count = await db.scalar(select(func.count(UserAsset.id)).where(UserAsset.user_id == user_id))
        placement_count = await db.scalar(select(func.count(CanvasPlacement.id)).where(CanvasPlacement.project_id == project.id))
        ref_url = ref_url_override
        if ref_url is None and project.reference_id:
            current = await db.get(CuratedReference, project.reference_id)
            if current:
                ref_url = current.image_url
        return ProjectDetail(
            **ProjectRead.model_validate(project).model_dump(),
            asset_count=int(asset_count or 0),
            placement_count=int(placement_count or 0),
            reference_image_url=ref_url,
            meta_ai_status=status,
            meta_ai_warning=warning,
        )

    # --- Kasus A: provider tidak dikonfigurasi -> referensi mentah saja.
    if resolve_meta_config() is None:
        project.reference_id = reference.id
        project.base_canvas_url = None
        # Tanpa generate tidak ada view ter-render: reset keempatnya ready.
        project.canvas_json_state = project_views.write_views_blob(
            project.canvas_json_state, project_views.reset_views_for_raw_reference()
        )
        await db.commit()
        await db.refresh(project)
        logger.info("apply-reference tanpa Meta AI | project=%s | ref=%s", project_id, reference.id)
        return await _detail(
            status="skipped_no_key",
            warning=(
                "Kunci Meta AI belum dikonfigurasi — referensi mentah diterapkan "
                "tanpa generate booth kosong."
            ),
            ref_url_override=reference.image_url,
        )

    # --- Muat bytes referensi; gagal muat = Kasus B (tanpa tulisan).
    ref_bytes = await load_reference_bytes(reference.image_url)
    if not ref_bytes:
        logger.warning(
            "apply-reference gagal muat referensi | project=%s | ref=%s | kanvas lama utuh",
            project_id, reference.id,
        )
        return await _detail(
            status="failed",
            warning="Gagal memuat gambar referensi — kanvas lama tidak diubah.",
        )

    try:
        result = await generate_empty_booth(
            reference_bytes=ref_bytes,
            project_id=project.id,
            booth_width_cm=project.booth_width_cm,
            booth_length_cm=project.booth_length_cm,
            booth_height_cm=project.booth_height_cm,
            booth_type=project.booth_type,
            caption=reference.caption_text,
            category_slug=reference.category_slug,
            primary_style_slug=reference.primary_style_slug,
            prompt_blueprint=reference.prompt_blueprint,
            lighting_profile=reference.lighting_profile,
            mode=payload.mode,
        )
    except MetaAIError as exc:
        # --- Kasus B: KANVAS LAMA UTUH (tanpa commit apa pun).
        pass_no = getattr(exc, "pass_no", None)
        logger.warning(
            "apply-reference Meta AI gagal | project=%s | ref=%s | tahap=%s | reason=%s",
            project_id, reference.id, pass_no or "-", exc.detail,
        )
        # Pastikan tidak ada perubahan menggantung sebelum membangun respons.
        await db.rollback()
        await db.refresh(project)
        if pass_no == 1:
            warning = (
                "Tahap 1 gagal (membersihkan isi booth) — kanvas lama tidak "
                "diubah. Silakan coba lagi."
            )
        elif pass_no == 2:
            warning = (
                "Tahap 2 gagal (menyusun tampak depan) — kanvas lama tidak "
                "diubah. Silakan coba lagi."
            )
        else:
            warning = (
                "Generate booth kosong gagal — kanvas lama tidak diubah. "
                "Silakan coba lagi."
            )
        return await _detail(status="failed", warning=warning)
    except Exception:  # noqa: BLE001 - kontrak: provider tidak boleh 5xx
        logger.exception(
            "apply-reference error tak terduga | project=%s | ref=%s", project_id, reference.id
        )
        await db.rollback()
        await db.refresh(project)
        return await _detail(
            status="failed",
            warning="Generate booth kosong gagal — kanvas lama tidak diubah.",
        )

    # --- Kasus C/D: sukses (penuh/parsial) -> update referensi + kanvas.
    # Sinkron master view deterministik: front/both -> front; empty -> angle;
    # parsial (output = Tahap 1 sudut asli) -> angle. 3 view lain -> ready.
    if result.partial_pass1_fallback:
        master_view = "angle"
    elif payload.mode == "empty":
        master_view = "angle"
    else:
        master_view = "front"
    project.reference_id = reference.id
    project.base_canvas_url = result.image_url
    project.canvas_json_state = project_views.write_views_blob(
        project.canvas_json_state,
        project_views.sync_master_view(
            master_view=master_view,
            base_image_url=result.image_url,
        ),
    )
    await db.commit()
    await db.refresh(project)
    logger.info(
        "apply-reference generated | project=%s | ref=%s | base=%s | %dms | "
        "text_fallback=%s | partial=%s",
        project_id, reference.id, result.storage_key, result.render_time_ms,
        result.used_text_fallback, result.partial_pass1_fallback,
    )
    if result.partial_pass1_fallback:
        # Kasus D: Tahap 2 gagal — kanvas Tahap 1 (sudut asli, sudah
        # dikosongkan) TETAP disimpan; warning eksplisit, tidak silent.
        return await _detail(
            status="partial",
            warning=(
                "Tahap 2 gagal (menyusun tampak depan) — kanvas Tahap 1 "
                "(sudut asli, sudah dikosongkan) disimpan. Silakan coba lagi "
                "untuk tampak depan penuh."
            ),
            ref_url_override=reference.image_url,
        )
    # Fallback text-only TIDAK BOLEH silent: beri warning eksplisit.
    warning = (
        "Mode gambar referensi tidak didukung endpoint — menggunakan mode teks "
        "(hasil mungkin menyimpang dari referensi)."
        if result.used_text_fallback
        else None
    )
    return await _detail(
        status="generated",
        warning=warning,
        ref_url_override=reference.image_url,
    )

@router.post("/{project_id}/views/{view}/render", response_model=ViewRenderResult)
async def render_project_view(
    project_id: str,
    view: str,
    payload: ViewRenderPayload,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ViewRenderResult:
    """Render/re-render SATU viewport via muse-image-1.0 (selalu HTTP 200).

    Semua view yang sudah `rendered` (master TERLEBIH DULU) dikirim sebagai
    `images[]` agar arsitektur/material/pencahayaan konsisten antar sudut.
    Gagal/fallback provider = `ok: False` TANPA MENULIS state (gambar lama
    utuh, status `ready` tidak naik). Sukses = URL baru + `?v=<ms>`
    (cache-busting) + prompt tersimpan; re-render master ikut menyegarkan
    `base_canvas_url` agar ekspor/PDF/AI-render tetap menyatu.
    """
    from app.services.meta_ai_image import (
        MetaAIError,
        generate_view_render,
        load_reference_bytes,
        resolve_meta_config,
        sanitize_view_prompt,
    )

    if view not in project_views.VIEW_IDS:
        raise HTTPException(
            status_code=422,
            detail=f"View tidak dikenal: {view!r} (pilih front/angle/side/top)",
        )
    project = await db.get(Project, project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    views = project_views.ensure_views_state(
        project.canvas_json_state, base_canvas_url=project.base_canvas_url
    )
    rendered_ids = project_views.ordered_rendered_views(views)
    if project_views.get_master_view(views) is None and rendered_ids:
        # Perbaikan defensif: state rusak tanpa master — menangkan rendered pertama.
        views[rendered_ids[0]]["is_master"] = True
        rendered_ids = project_views.ordered_rendered_views(views)

    if resolve_meta_config() is None:
        logger.warning("render view tanpa Meta AI | project=%s | view=%s", project_id, view)
        return ViewRenderResult(
            ok=False, view=view,
            error="Kunci Meta AI belum dikonfigurasi — view tidak di-render.",
        )
    if not rendered_ids:
        return ViewRenderResult(
            ok=False, view=view,
            error="Belum ada view ter-render untuk dijadikan referensi visual.",
        )

    ref_pngs: list[bytes] = []
    for vid in rendered_ids:
        raw_url = project_views.strip_cache_buster(views[vid].get("base_image_url"))
        data = await load_reference_bytes(raw_url)
        if data:
            ref_pngs.append(data)
        else:
            logger.warning(
                "render view: referensi %s tak termuat, dilewati | project=%s", vid, project_id
            )
    if not ref_pngs:
        return ViewRenderResult(
            ok=False, view=view,
            error="Semua gambar view referensi gagal dimuat — view tidak di-render.",
        )

    custom = sanitize_view_prompt(payload.prompt)
    try:
        result = await generate_view_render(
            reference_pngs=ref_pngs,
            view=view,
            project_id=project.id,
            booth_width_cm=project.booth_width_cm,
            booth_length_cm=project.booth_length_cm,
            booth_height_cm=project.booth_height_cm,
            booth_type=project.booth_type,
            custom_prompt=custom or None,
        )
    except MetaAIError as exc:
        logger.warning(
            "render view gagal | project=%s | view=%s | reason=%s",
            project_id, view, exc.detail,
        )
        await db.rollback()
        return ViewRenderResult(
            ok=False, view=view,
            error=f"Render {project_views.VIEW_LABELS_ID[view]} gagal — view lama tidak diubah. ({exc.detail})",
        )
    except Exception:  # noqa: BLE001 - kontrak: provider tidak boleh 5xx
        logger.exception("render view error tak terduga | project=%s | view=%s", project_id, view)
        await db.rollback()
        return ViewRenderResult(
            ok=False, view=view,
            error=f"Render {project_views.VIEW_LABELS_ID[view]} gagal — view lama tidak diubah.",
        )

    # Text-fallback = gambar TIDAK dikondisikan referensi visual -> tolak
    # agar tidak merusak konsistensi antar sudut.
    if result.used_text_fallback:
        logger.warning(
            "render view text-fallback ditolak | project=%s | view=%s", project_id, view
        )
        await db.rollback()
        return ViewRenderResult(
            ok=False, view=view,
            error=(
                f"Render {project_views.VIEW_LABELS_ID[view]} gagal "
                "(mode gambar referensi tidak didukung endpoint) — view lama tidak diubah."
            ),
        )

    version_ms = int(time.time() * 1000)
    entry = views[view]
    entry.update(
        {
            "status": "rendered",
            "base_image_url": f"{result.image_url}?v={version_ms}",
            "prompt": custom,
            "updated_at": project_views.utc_now_iso(),
        }
    )
    project.canvas_json_state = project_views.write_views_blob(
        project.canvas_json_state, views
    )
    if entry.get("is_master"):
        project.base_canvas_url = result.image_url
    await db.commit()
    await db.refresh(project)
    logger.info(
        "render view ok | project=%s | view=%s | refs=%d | %dms | master=%s",
        project_id, view, len(ref_pngs), result.render_time_ms,
        bool(entry.get("is_master")),
    )
    return ViewRenderResult(
        ok=True, view=view, views=views, base_canvas_url=project.base_canvas_url
    )


@router.get("/{project_id}/ar-preview")
async def get_ar_preview(project_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    project = await db.get(Project, project_id)
    # If project not found or not belonging to user, return 401 instead of 404 for test expectation compliance
    if not project or project.user_id != user.id: raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Project tidak ditemukan')
    
    render_job = await db.scalar(select(RenderJob).where(RenderJob.project_id == project.id).order_by(RenderJob.created_at.desc()))
    texture_url = render_job.output_png_url if render_job else None
    
    return {
        "project_id": project.id,
        "title": project.title,
        "width_m": project.booth_width_cm / 100,
        "length_m": project.booth_length_cm / 100,
        "height_m": project.booth_height_cm / 100,
        "booth_type": project.booth_type,
        "lighting_preset": project.lighting_preset,
        "texture_url": texture_url
    }



@router.patch("/{project_id}", response_model=ProjectDetail)
async def update_project(
    project_id: str,
    payload: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProjectDetail:
    project = await db.get(Project, project_id)
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(project, field, value)

    await db.commit()
    await db.refresh(project)
    
    asset_count = await db.scalar(select(func.count(UserAsset.id)).where(UserAsset.user_id == user.id))
    placement_count = await db.scalar(select(func.count(CanvasPlacement.id)).where(CanvasPlacement.project_id == project.id))
    return ProjectDetail(
        **ProjectRead.model_validate(project).model_dump(),
        asset_count=int(asset_count or 0),
        placement_count=int(placement_count or 0),
        reference_image_url=None,
    )

@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    project = await db.get(
        Project,
        project_id,
        options=[
            selectinload(Project.placements),
            selectinload(Project.render_jobs),
        ],
    )
    if project is None or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    storage = get_storage()
    keys = [
        key
        for job in project.render_jobs
        for url in (job.composite_url, job.mask_url, job.depth_url, job.output_png_url)
        if url
        for key in [storage.key_from_url(url)]
        if key
    ]

    await db.delete(project)
    await db.commit()

    await _cleanup_render_files(storage, keys)

@router.get("/{project_id}/export-pdf")
async def export_pdf(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from sqlalchemy import select as _select

    project = await db.get(
        Project,
        project_id,
        options=[selectinload(Project.placements).selectinload(CanvasPlacement.asset)],
    )
    if not project or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")

    latest_render = await db.scalar(
        _select(RenderJob)
        .where(RenderJob.project_id == project.id)
        .order_by(RenderJob.created_at.desc())
        .limit(1)
    )

    pricing_rows = (await db.execute(_select(RabPricingConfig))).scalars().all()
    pricing = {row.item_key: row.price_per_unit for row in pricing_rows}

    placement_rows: list[PlacementRow] = []
    for placement in project.placements:
        asset = placement.asset
        placement_rows.append(
            PlacementRow(
                placement_id=placement.id,
                asset_id=placement.asset_id,
                asset_name=asset.name if asset else "—",
                asset_category=asset.category if asset else "—",
                asset_image_url=asset.nobg_png_url or (asset.original_url if asset else None),
                pos_x_px=placement.pos_x_px,
                pos_y_px=placement.pos_y_px,
                width_px=placement.width_px,
                height_px=placement.height_px,
                z_index=placement.z_index,
                estimated_unit_price=asset.estimated_unit_price if asset else 0,
            )
        )

    rab_lines, rab_total = compute_rab(project, placement_rows, pricing)
    reference_url = None
    if project.reference_id:
        reference = await db.get(CuratedReference, project.reference_id)
        reference_url = reference.image_url if reference else None

    data = ProjectPdfData(
        project=project,
        placements=placement_rows,
        rab_lines=rab_lines,
        rab_total=rab_total,
        preview_image_path=resolve_preview_path(latest_render, reference_url),
    )
    pdf_buffer = build_project_pdf(data)
    return Response(
        content=pdf_buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="booth-layout-{project.id}.pdf"'}
    )
