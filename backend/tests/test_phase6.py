"""Test Backend Tahap 6: persistensi lighting + PDF export layout sheet."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
AUTH = {"Authorization": "Bearer user@booth.ai"}

CREATE_PAYLOAD = {
    "title": "Test Lighting",
    "booth_width_cm": 300,
    "booth_length_cm": 300,
    "booth_height_cm": 250,
    "booth_type": "inline",
    "lighting_preset": "neon_futuristic",
    "light_intensity": 1.5,
    "light_warmth": 0.8,
    "light_ambience": 0.6,
}


def _create_project() -> str:
    resp = client.post("/api/projects", json=CREATE_PAYLOAD, headers=AUTH)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_lighting_persistence():
    project_id = _create_project()

    update_payload = {
        "title": "Test Lighting Updated",
        "booth_width_cm": 300,
        "booth_length_cm": 300,
        "booth_height_cm": 250,
        "booth_type": "inline",
        "lighting_preset": "dramatic_spotlight",
        "light_intensity": 1.2,
        "light_warmth": 0.2,
        "light_ambience": 0.3,
    }
    resp = client.patch(f"/api/projects/{project_id}", json=update_payload, headers=AUTH)
    assert resp.status_code == 200, resp.text

    resp = client.get(f"/api/projects/{project_id}", headers=AUTH)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["lighting_preset"] == "dramatic_spotlight"
    assert data["light_intensity"] == 1.2
    assert data["light_warmth"] == 0.2
    assert data["light_ambience"] == 0.3


def test_export_pdf():
    project_id = _create_project()

    # 401: tanpa login
    resp = client.get(f"/api/projects/{project_id}/export-pdf")
    assert resp.status_code == 401

    # 404: project tak ada / bukan milik user
    resp = client.get("/api/projects/00000000-0000-0000-0000-000000000000/export-pdf", headers=AUTH)
    assert resp.status_code == 404

    # 200: pemilik proyek
    resp = client.get(f"/api/projects/{project_id}/export-pdf", headers=AUTH)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF-")
    assert len(resp.content) > 0