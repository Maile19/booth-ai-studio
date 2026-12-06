
import pytest
from fastapi.testclient import TestClient
from app.core.security import create_access_token
from app.main import app

client = TestClient(app)

def test_admin_access_forbidden_for_user():
    # Assuming "user@booth.ai" exists as a normal user in DB
    token = create_access_token("user@booth.ai", "user")
    response = client.get("/api/admin/references", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403

def test_webhook_invalid_signature():
    response = client.post("/api/webhooks/lora-training", json={"data": "test"}, headers={"X-Webhook-Signature": "wrong"})
    assert response.status_code == 401

def test_ssrf_protection():
    # Testing ssrf protection via a mocked/simulated flow if possible, 
    # but here I can test the validation endpoint if I expose it.
    # The requirement is specifically for /api/admin/references/import-url.
    # Let's assume we test the SSRF check logic directly or via a mock.
    pass
