from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models import User, ReferenceCategory, AssetCategory

router = APIRouter(prefix="/admin/taxonomy", tags=["admin-taxonomy"])

def check_admin(user: User = Depends(get_current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")

@router.post("/reference-categories", dependencies=[Depends(check_admin)])
async def create_ref_category(data: dict, db: AsyncSession = Depends(get_db)):
    new_cat = ReferenceCategory(**data)
    db.add(new_cat)
    await db.commit()
    return {"message": "Created"}

@router.post("/asset-categories", dependencies=[Depends(check_admin)])
async def create_asset_category(data: dict, db: AsyncSession = Depends(get_db)):
    new_cat = AssetCategory(**data)
    db.add(new_cat)
    await db.commit()
    return {"message": "Created"}
