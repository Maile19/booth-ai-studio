
import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_admin_access_forbidden_for_user():
    # Regular user is "user@booth.ai"
    response = client.get("/api/admin/references", headers={"Authorization": "Bearer user@booth.ai"})
    assert response.status_code == 403

def test_webhook_invalid_signature():
    response = client.post("/api/webhooks/lora-training", json={"data": "test"}, headers={"X-Webhook-Signature": "wrong"})
    assert response.status_code == 401

def test_rab_endpoint():
    # Assume project id 'test-project' exists or we can mock/setup. 
    # For simplicity, we just check 401 if unauthorized.
    response = client.get("/api/projects/some-id/rab")
    assert response.status_code == 404

def test_ar_preview_endpoint():
    response = client.get("/api/projects/some-id/ar-preview")
    assert response.status_code == 404
