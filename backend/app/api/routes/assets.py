from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User, UserAsset
from app.db.session import get_db
from app.schemas.asset import (
    MAX_UNIT_PRICE,
    MAX_UPLOAD_BYTES,
    AssetCategory,
    AssetRead,
    AssetUploadResult,
    ImageValidationError,
    sniff_image,
)
from app.services.bg_removal import remove_background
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
    """Hapus objek yang sudah tersimpan ketika langkah berikutnya gagal (anti-orphan)."""
    for key in keys:
        try:
            await storage.delete(key)
        except Exception as exc:  # noqa: BLE001 - pembersihan tidak boleh menutupi error asli
            logger.warning("gagal menghapus objek storage %s: %s", key, exc)


@router.post("", response_model=AssetUploadResult, status_code=status.HTTP_201_CREATED)
async def upload_asset(
    file: UploadFile = File(..., description="Foto barang (jpg/png/webp, maks 10 MB)"),
    name: str = Form(..., min_length=1, max_length=120),
    category: AssetCategory = Form(...),
    dim_length_cm: float = Form(..., gt=0, le=3000),
    dim_width_cm: float = Form(..., gt=0, le=3000),
    dim_height_cm: float = Form(..., gt=0, le=3000),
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

    # Deteksi dari ISI file: header Content-Type kiriman klien tidak dipercaya.
    try:
        content_type, ext, px_w, px_h = sniff_image(data)
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc

    if declared and declared != content_type:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Tipe file tidak cocok dengan isinya (dikirim {declared}, isi {content_type})",
        )

    storage = get_storage()
    saved_keys: list[str] = []
    try:
        original_key = f"assets/{user.id}/{uuid.uuid4().hex}{ext}"
        original_url = await storage.save(original_key, data, content_type)
        saved_keys.append(original_key)

        bg = await remove_background(data, file.filename or f"upload{ext}", content_type)
        nobg_url: str | None = None
        if bg.status == "done" and bg.png_bytes:
            nobg_key = f"assets/{user.id}/{uuid.uuid4().hex}_nobg.png"
            nobg_url = await storage.save(nobg_key, bg.png_bytes, "image/png")
            saved_keys.append(nobg_key)

        asset = UserAsset(
            user_id=user.id,
            name=clean_name,
            category=category,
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
        bg_removal_status=bg.status,  # type: ignore[arg-type]
        bg_removal_reason=bg.reason,
        pixel_width=px_w,
        pixel_height=px_h,
    )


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

    # Baris DB sudah hilang; objek storage dibersihkan best-effort agar tidak jadi orphan.
    storage = get_storage()
    keys = [k for k in (storage.key_from_url(u) for u in urls if u) if k]
    await _cleanup(storage, keys)
