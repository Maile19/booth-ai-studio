"""CRUD penempatan aset di kanvas + penyimpanan canvas state.

Semua endpoint memakai `extra="forbid"` dan memeriksa kepemilikan proyek/aset,
sehingga user tidak bisa menyentuh kanvas user lain.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import CanvasPlacement, Project, User, UserAsset
from app.db.session import get_db
from app.schemas.placement import (
    CanvasStatePayload,
    CanvasStateRead,
    PlacementCreate,
    PlacementRead,
    PlacementUpdate,
)

router = APIRouter(prefix="/projects", tags=["placements"])


async def _owned_project(db: AsyncSession, project_id: str, user: User) -> Project:
    project = await db.get(Project, project_id)
    if project is None or project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project tidak ditemukan")
    return project


def _to_read(placement: CanvasPlacement, asset: UserAsset | None) -> PlacementRead:
    return PlacementRead(
        **{
            "id": placement.id,
            "project_id": placement.project_id,
            "asset_id": placement.asset_id,
            "pos_x_px": placement.pos_x_px,
            "pos_y_px": placement.pos_y_px,
            "width_px": placement.width_px,
            "height_px": placement.height_px,
            "scale_ratio": placement.scale_ratio,
            "rotation_deg": placement.rotation_deg,
            "z_index": placement.z_index,
            "flip_x": placement.flip_x,
            "is_locked": placement.is_locked,
            "updated_at": placement.updated_at,
        },
        asset_name=asset.name if asset else None,
        asset_category=asset.category if asset else None,
        asset_image_url=(asset.nobg_png_url or asset.original_url) if asset else None,
        asset_dim_length_cm=asset.dim_length_cm if asset else None,
        asset_dim_width_cm=asset.dim_width_cm if asset else None,
        asset_dim_height_cm=asset.dim_height_cm if asset else None,
    )


async def _touch(db: AsyncSession, project: Project) -> None:
    await db.execute(
        Project.__table__.update().where(Project.id == project.id).values(updated_at=func.now())
    )


@router.get("/{project_id}/placements", response_model=list[PlacementRead])
async def list_placements(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[PlacementRead]:
    await _owned_project(db, project_id, user)
    rows = (
        await db.execute(
            select(CanvasPlacement, UserAsset)
            .outerjoin(UserAsset, UserAsset.id == CanvasPlacement.asset_id)
            .where(CanvasPlacement.project_id == project_id)
            .order_by(CanvasPlacement.z_index.asc(), CanvasPlacement.updated_at.asc())
        )
    ).all()
    return [_to_read(pl, asset) for pl, asset in rows]


@router.post(
    "/{project_id}/placements",
    response_model=PlacementRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_placement(
    project_id: str,
    payload: PlacementCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> PlacementRead:
    project = await _owned_project(db, project_id, user)

    asset = await db.get(UserAsset, payload.asset_id)
    if asset is None or asset.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aset tidak ditemukan")

    placement = CanvasPlacement(
        project_id=project.id,
        asset_id=asset.id,
        pos_x_px=payload.pos_x_px,
        pos_y_px=payload.pos_y_px,
        width_px=payload.width_px,
        height_px=payload.height_px,
        scale_ratio=payload.scale_ratio,
        rotation_deg=payload.rotation_deg,
        z_index=payload.z_index,
        flip_x=payload.flip_x,
        is_locked=payload.is_locked,
    )
    db.add(placement)
    await _touch(db, project)
    await db.commit()
    await db.refresh(placement)
    return _to_read(placement, asset)


@router.patch("/{project_id}/placements/{placement_id}", response_model=PlacementRead)
async def update_placement(
    project_id: str,
    placement_id: str,
    payload: PlacementUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> PlacementRead:
    project = await _owned_project(db, project_id, user)
    placement = await db.get(CanvasPlacement, placement_id)
    if placement is None or placement.project_id != project.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Penempatan tidak ditemukan")

    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    if changes:
        for field, value in changes.items():
            setattr(placement, field, value)
        await _touch(db, project)
        await db.commit()
        await db.refresh(placement)

    asset = await db.get(UserAsset, placement.asset_id)
    return _to_read(placement, asset)


@router.delete("/{project_id}/placements/{placement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_placement(
    project_id: str,
    placement_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    project = await _owned_project(db, project_id, user)
    placement = await db.get(CanvasPlacement, placement_id)
    if placement is None or placement.project_id != project.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Penempatan tidak ditemukan")
    await db.delete(placement)
    await _touch(db, project)
    await db.commit()


@router.put("/{project_id}/canvas-state", response_model=CanvasStateRead)
async def put_canvas_state(
    project_id: str,
    payload: CanvasStatePayload,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CanvasStateRead:
    project = await _owned_project(db, project_id, user)
    project.canvas_json_state = payload.canvas_json_state
    project.lighting_preset = payload.lighting_preset
    project.light_intensity = payload.light_intensity
    project.light_warmth = payload.light_warmth
    project.light_ambience = payload.light_ambience
    await _touch(db, project)
    await db.commit()
    await db.refresh(project)
    return CanvasStateRead(
        canvas_json_state=project.canvas_json_state,
        lighting_preset=project.lighting_preset,
        light_intensity=project.light_intensity,
        light_warmth=project.light_warmth,
        light_ambience=project.light_ambience,
        updated_at=project.updated_at,
    )


@router.get("/{project_id}/canvas-state", response_model=CanvasStateRead)
async def get_canvas_state(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CanvasStateRead:
    project = await _owned_project(db, project_id, user)
    return CanvasStateRead(
        canvas_json_state=project.canvas_json_state,
        lighting_preset=project.lighting_preset,
        light_intensity=project.light_intensity,
        light_warmth=project.light_warmth,
        light_ambience=project.light_ambience,
        updated_at=project.updated_at,
    )
