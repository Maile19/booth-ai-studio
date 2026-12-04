from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from app.db.session import get_db, AsyncSessionLocal
from app.api.routes.auth import get_current_admin
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.db.models import CuratedReference, AiModelLora, RabPricingConfig, User, Project, RenderJob, LoraTrainingJob
from app.schemas.reference import ReferenceCreate, Reference
from app.schemas.lora import LoRATrainCreate, LoRA
from app.schemas.rab import RabConfigUpdate, RabConfig
from app.services.system_monitor import get_system_metrics
from typing import List, Optional
import hashlib
from PIL import Image
import io

router = APIRouter(prefix="/admin", dependencies=[Depends(get_current_admin)])

@router.get("/references", response_model=List[Reference])
async def get_references(db: Session = Depends(get_db), category: Optional[str] = None, status: Optional[str] = None):
    query = select(CuratedReference)
    if category:
        query = query.where(CuratedReference.category_slug == category)
    if status:
        query = query.where(CuratedReference.status == status)
    return db.scalars(query).all()

@router.post("/references/upload")
async def upload_reference(
    file: UploadFile = File(...),
    category_slug: str = "tech-minimalist",
    db: Session = Depends(get_db)
):
    # Basic validation
    image = Image.open(file.file)
    if image.width < 600 or image.height < 400:
        raise HTTPException(status_code=400, detail="Resolution too low")
    
    # Hash
    content = await file.read()
    hash_obj = hashlib.sha256(content)
    file_hash = hash_obj.hexdigest()
    
    # Check duplicate
    # (Simplified for brevity - assumes logic for checking exists, or just skipping here)
    
    # Create object
    ref = CuratedReference(
        image_url=f"/storage/refs/{file_hash}.png", # Mock URL
        category_slug=category_slug,
        resolution=f"{image.width}x{image.height}"
    )
    db.add(ref)
    db.commit()
    return ref

@router.patch("/references/{ref_id}", response_model=Reference)
async def update_reference(ref_id: str, data: dict, db: Session = Depends(get_db)):
    ref = db.scalar(select(CuratedReference).where(CuratedReference.id == ref_id))
    if not ref:
        raise HTTPException(status_code=404, detail="Not found")
    for key, value in data.items():
        setattr(ref, key, value)
    db.commit()
    db.refresh(ref)
    return ref

@router.delete("/references/{ref_id}")
async def delete_reference(ref_id: str, db: Session = Depends(get_db)):
    ref = db.scalar(select(CuratedReference).where(CuratedReference.id == ref_id))
    if not ref:
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(ref)
    db.commit()
    return {"ok": True}

# LoRA
@router.get("/loras", response_model=List[LoRA])
async def get_loras(db: Session = Depends(get_db)):
    return db.scalars(select(AiModelLora)).all()

@router.post("/loras/train", response_model=LoRA)
async def train_lora(data: LoRATrainCreate, db: Session = Depends(get_db)):
    lora = AiModelLora(
        name=data.name,
        category_slug=data.category_slug,
        base_model=data.base_model,
        trigger_word=data.trigger_word,
        training_status="ready" # Mocked to ready immediately for testing
    )
    db.add(lora)
    db.commit()
    return lora

@router.patch("/loras/{lora_id}", response_model=LoRA)
async def toggle_lora(lora_id: str, is_active: bool, db: Session = Depends(get_db)):
    lora = db.scalar(select(AiModelLora).where(AiModelLora.id == lora_id))
    if not lora:
        raise HTTPException(status_code=404, detail="Not found")
    lora.is_active = is_active
    db.commit()
    db.refresh(lora)
    return lora

# RAB
@router.get("/rab-config", response_model=RabConfig)
async def get_rab(db: Session = Depends(get_db)):
    configs = db.scalars(select(RabPricingConfig)).all()
    return {"pricing": {c.item_key: float(c.price_per_unit) for c in configs}}

@router.put("/rab-config")
async def update_rab(data: RabConfigUpdate, db: Session = Depends(get_db)):
    for key, val in data.pricing.items():
        conf = db.scalar(select(RabPricingConfig).where(RabPricingConfig.item_key == key))
        if conf:
            conf.price_per_unit = int(val)
        else:
            new_conf = RabPricingConfig(item_key=key, label=key, unit="unit", price_per_unit=int(val))
            db.add(new_conf)
    db.commit()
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
            "replicate_render": "configured",
            "bg_removal": "configured",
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
            "status": j.status,
            "provider": j.provider,
            "fallback_reason": j.fallback_reason,
            "artifact_url": j.artifact_url,
            "created_at": j.created_at.isoformat()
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

