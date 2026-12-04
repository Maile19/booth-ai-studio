import pytest
from sqlalchemy import select
from app.db.models import LoraTrainingJob
from app.db.session import AsyncSessionLocal

def test_admin_access_lora_and_metrics(client, auth_headers, admin_headers):
    # Non-admin access
    assert client.get("/api/admin/lora-jobs", headers=auth_headers).status_code == 403
    assert client.get("/api/admin/system-monitor", headers=admin_headers).status_code == 200
    
    # Admin access
    assert client.get("/api/admin/lora-jobs", headers=admin_headers).status_code == 200
    res = client.get("/api/admin/system-monitor", headers=admin_headers)
    assert res.status_code == 200
    data = res.json()
    assert "system" in data
    assert "database" in data
    assert "integrations" in data

from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import AsyncSessionLocal as SessionLocal

def test_lora_job_lifecycle(client, admin_headers):
    # Create
    res = client.post("/api/admin/lora-jobs", json={"name": "test-lora", "trigger_word": "test-word"}, headers=admin_headers)
    assert res.status_code == 200
    job_id = res.json()["id"]
    
    # List
    res = client.get("/api/admin/lora-jobs", headers=admin_headers)
    assert any(j["id"] == job_id for j in res.json())
    
    # Simulate success
    import asyncio
    async def _update():
        async with SessionLocal() as db:
            job = await db.scalar(select(LoraTrainingJob).where(LoraTrainingJob.id == job_id))
            if job:
                job.status = "succeeded"
                job.artifact_url = "http://test/model.safetensors"
                await db.commit()
    asyncio.run(_update())
    
    # Activate
    res = client.patch(f"/api/admin/lora-jobs/{job_id}/activate", headers=admin_headers)
    assert res.status_code == 200



