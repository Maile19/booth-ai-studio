from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.api.deps import get_current_user
from app.db.models import User, UserAsset
from app.db.session import get_db
from app.schemas.asset import (
    MAX_NOBG_UPLOAD_BYTES,
    MAX_UNIT_PRICE,
    MAX_UPLOAD_BYTES,
    AssetRead,
    AssetUploadResult,
    ImageValidationError,
    sniff_image,
)
from app.services.bg_removal import BgRemovalResult, remove_background
from app.services.asset_classifier import classify_uploaded_asset
from app.storage import get_storage

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=list[AssetRead])
async def list_assets(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[UserAsset]:
    result = await db.execute(
        select(UserAsset).where(UserAsset.user_id == user.id).order_by(UserAsset.created_at.desc())
    )
    return list(result.scalars())


async def _cleanup(storage, keys: list[str]) -> None:
    for key in keys:
        try:
            await storage.delete(key)
        except Exception as exc:
            logger.warning("gagal menghapus objek storage %s: %s", key, exc)


@router.post("/auto-classify")
async def auto_classify_asset(
    file: UploadFile = File(...),
    name_hint: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="File kosong")
    
    classification = await classify_uploaded_asset(data, file.filename or "upload.jpg", name_hint, db)
    return classification


@router.post("", response_model=AssetUploadResult, status_code=status.HTTP_201_CREATED)
async def upload_asset(
    file: UploadFile = File(..., description="Foto barang (jpg/png/webp, maks 10 MB)"),
    nobg_file: UploadFile | None = File(None, description="PNG transparan hasil background removal di browser (maks 12 MB)"),
    name: str = Form(..., min_length=1, max_length=120),
    category: str = Form("other"),
    category_slug: str | None = Form(None),
    placement_zone: str | None = Form(None),
    dim_length_cm: float | None = Form(None, gt=0, le=3000),
    dim_width_cm: float | None = Form(None, gt=0, le=3000),
    dim_height_cm: float | None = Form(None, gt=0, le=3000),
    estimated_unit_price: int = Form(0, ge=0, le=MAX_UNIT_PRICE),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AssetUploadResult:
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Nama aset tidak boleh kosong")

    declared = (file.content_type or "").split(";")[0].strip().lower()
    if declared and not declared.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Tipe file tidak didukung: {declared}. Gunakan JPG/PNG/WEBP.",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File kosong")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Ukuran file melebihi 10 MB",
        )

    try:
        content_type, ext, px_w, px_h = sniff_image(data)
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc

    nobg_bytes: bytes | None = None
    if nobg_file is not None:
        nobg_declared = (nobg_file.content_type or "").split(";")[0].strip().lower()
        if nobg_declared and nobg_declared not in {"image/png", "application/octet-stream"}:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Tipe nobg_file harus PNG (diterima: {nobg_declared})",
            )
        raw_nobg = await nobg_file.read()
        if raw_nobg:
            if len(raw_nobg) > MAX_NOBG_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Ukuran file PNG tanpa background melebihi 12 MB",
                )
            try:
                nobg_ct, _, _, _ = sniff_image(raw_nobg)
            except ImageValidationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail=f"nobg_file tidak valid: {exc}",
                ) from exc
            if nobg_ct != "image/png":
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail=f"nobg_file harus berformat PNG (terdeteksi: {nobg_ct})",
                )
            nobg_bytes = raw_nobg

    # Auto classify if missing or auto
    auto_classified_flag = False
    if not category_slug or category_slug == "auto":
        classified = await classify_uploaded_asset(data, file.filename or "upload.jpg", clean_name, db)
        category_slug = classified["category_slug"]
        placement_zone = placement_zone or classified["placement_zone"]
        # Klasifier mengembalikan estimated_width/depth/height (cm). Petakan ke
        # dimensi aset: panjang ≈ lebar (dari depan), lebar ≈ kedalaman, tinggi.
        dim_width_cm = dim_width_cm or classified["estimated_width_cm"]
        dim_length_cm = dim_length_cm or classified["estimated_depth_cm"]
        dim_height_cm = dim_height_cm or classified["estimated_height_cm"]
        auto_classified_flag = True

    dim_length_cm = dim_length_cm or 50.0
    dim_width_cm = dim_width_cm or 50.0
    dim_height_cm = dim_height_cm or 80.0

    storage = get_storage()
    saved_keys: list[str] = []
    try:
        original_key = f"assets/{user.id}/{uuid.uuid4().hex}{ext}"
        original_url = await storage.save(original_key, data, content_type)
        saved_keys.append(original_key)

        if nobg_bytes is not None:
            bg = BgRemovalResult(status="done", png_bytes=nobg_bytes)
        elif settings.bg_removal_server_enabled:
            bg = await remove_background(data, file.filename or f"upload{ext}", content_type)
        else:
            bg = BgRemovalResult(
                status="skipped",
                reason="Background removal dijalankan di browser (atau dilewati)",
            )

        nobg_url: str | None = None
        if bg.status == "done" and bg.png_bytes:
            nobg_key = f"assets/{user.id}/{uuid.uuid4().hex}_nobg.png"
            nobg_url = await storage.save(nobg_key, bg.png_bytes, "image/png")
            saved_keys.append(nobg_key)

        asset = UserAsset(
            user_id=user.id,
            name=clean_name,
            category=category,
            category_slug=category_slug,
            placement_zone=placement_zone,
            auto_classified=auto_classified_flag,
            original_url=original_url,
            nobg_png_url=nobg_url,
            dim_length_cm=dim_length_cm,
            dim_width_cm=dim_width_cm,
            dim_height_cm=dim_height_cm,
            estimated_unit_price=estimated_unit_price,
        )
        db.add(asset)
        await db.commit()
        await db.refresh(asset)
    except HTTPException:
        await db.rollback()
        await _cleanup(storage, saved_keys)
        raise
    except Exception:
        await db.rollback()
        await _cleanup(storage, saved_keys)
        logger.exception("upload aset gagal untuk user %s", user.id)
        raise

    return AssetUploadResult(
        **AssetRead.model_validate(asset).model_dump(),
        bg_removal_status=bg.status,
        bg_removal_reason=bg.reason,
        pixel_width=px_w,
        pixel_height=px_h,
    )


@router.patch("/{asset_id}", response_model=AssetRead)
async def update_asset(
    asset_id: str,
    payload: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    asset = await db.get(UserAsset, asset_id)
    if asset is None or asset.user_id != user.id:
        raise HTTPException(status_code=404, detail="Aset tidak ditemukan")
    
    if "category_slug" in payload:
        asset.category_slug = payload["category_slug"]
    if "placement_zone" in payload:
        asset.placement_zone = payload["placement_zone"]
    if "name" in payload:
        asset.name = payload["name"]
    if "estimated_unit_price" in payload:
        asset.estimated_unit_price = payload["estimated_unit_price"]

    await db.commit()
    await db.refresh(asset)
    return asset


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    asset = await db.get(UserAsset, asset_id)
    if asset is None or asset.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aset tidak ditemukan")

    urls = [asset.original_url, asset.nobg_png_url]
    await db.delete(asset)
    await db.commit()

    storage = get_storage()
    keys = [k for k in (storage.key_from_url(u) for u in urls if u) if k]
    await _cleanup(storage, keys)
