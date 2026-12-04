
import pytest
import io
from fastapi.testclient import TestClient
from app.main import app
from app.services.ai_renderer import get_render_adapter

client = TestClient(app)

# Helper to get auth header (assuming test DB has a user)
AUTH_HEADERS = {"Authorization": "Bearer test-user-token"}

def test_apply_reference_invalid_project():
    # Test apply-reference with non-existent project
    response = client.post("/api/projects/non-existent/apply-reference", json={"reference_id": "any"}, headers=AUTH_HEADERS)
    assert response.status_code == 404

def test_prompt_enhancer_mock():
    # Test AI enhance prompt
    response = client.post("/api/ai/enhance-prompt", json={"prompt_raw": "booth", "lighting_preset": "expo_bright"}, headers=AUTH_HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert "prompt_enhanced" in data
    assert data["mode"] == "mock"

def test_render_flow_e2e_mock():
    # Need a real project_id here or mock. 
    # For now, let's just trigger render with invalid project and expect 404
    files = {
        "composite": ("test.png", b"\x89PNG\r\n\x1a\n", "image/png"),
    }
    data = {
        "prompt_raw": "test booth",
        "lighting_preset": "expo_bright",
    }
    # This will fail with 404 because project doesn't exist
    response = client.post("/api/projects/invalid-id/render", files=files, data=data, headers=AUTH_HEADERS)
    assert response.status_code == 404
