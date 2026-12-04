from fastapi import APIRouter, Request, Header, HTTPException, Depends
from app.core.config import settings
import hmac
import hashlib

router = APIRouter(prefix="/webhooks")

async def verify_signature(
    request: Request,
    x_webhook_signature: str = Header(...)
):
    body = await request.body()
    expected_signature = hmac.new(
        settings.webhook_hmac_secret.encode(),
        body,
        hashlib.sha256
    ).hexdigest()
    
    if not hmac.compare_digest(expected_signature, x_webhook_signature):
        raise HTTPException(status_code=401, detail="Invalid signature")

@router.post("/lora-training", dependencies=[Depends(verify_signature)])
async def lora_webhook(data: dict):
    # Process webhook
    return {"status": "received"}
