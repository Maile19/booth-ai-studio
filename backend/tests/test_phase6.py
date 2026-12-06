"""Test Backend Tahap 6: persistensi lighting + PDF export layout sheet."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.core.security import create_access_token
from app.db.models import Project
from app.main import app
from app.services.pdf_exporter import (
    PlacementRow,
    ProjectPdfData,
    RabLineItem,
    build_project_pdf,
)

client = TestClient(app)
AUTH = {"Authorization": f"Bearer {create_access_token('user@booth.ai', 'user')}"}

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


def _create_project(**overrides):
    payload = {**CREATE_PAYLOAD, **overrides}
    resp = client.post("/api/projects", json=payload, headers=AUTH)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _make_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (160, 100), (30, 110, 200)).save(path)
    return path


def _pdf_text(pdf_bytes: bytes) -> str:
    from io import BytesIO

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _pdf_has_image(pdf_bytes: bytes) -> bool:
    from io import BytesIO

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(pdf_bytes))
    for page in reader.pages:
        resources = page.get("/Resources", {})
        xobjects = resources.get("/XObject", {}) if resources else {}
        if xobjects:
            return True
    return False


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


def test_lighting_partial_patch_keeps_other_fields():
    project_id = _create_project()
    # patch hanya lighting
    resp = client.patch(
        f"/api/projects/{project_id}",
        json={"lighting_preset": "neon_futuristic", "light_intensity": 1.75, "light_warmth": 0.35, "light_ambience": 0.65},
        headers=AUTH,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["title"] == "Test Lighting"  # tidak diubah
    assert data["booth_width_cm"] == 300
    assert data["lighting_preset"] == "neon_futuristic"
    assert data["light_intensity"] == 1.75
    assert data["light_warmth"] == 0.35
    assert data["light_ambience"] == 0.65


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


def test_export_pdf_with_assets_and_rab_breakdown(db_path):
    project_id = _create_project()

    # Siapkan aset + placement lewat DB (tidak perlu endpoint upload)
    connection = sqlite3.connect(str(db_path))
    try:
        user_id = connection.execute("SELECT id FROM users WHERE email = 'user@booth.ai'").fetchone()[0]
        asset_id = f"asset-pdf-{project_id}"
        connection.execute(
            """INSERT INTO user_assets
               (id, user_id, name, category, original_url, nobg_png_url,
                dim_length_cm, dim_width_cm, dim_height_cm, estimated_unit_price)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (asset_id, user_id, "Meja konferensi", "table", "/media/a.png", "/media/a.png",
             80, 120, 75, 150000),
        )
        connection.execute(
            """INSERT INTO canvas_placements
               (id, project_id, asset_id, pos_x_px, pos_y_px, width_px, height_px,
                scale_ratio, rotation_deg, z_index, flip_x, is_locked)
               VALUES (?, ?, ?, 10, 20, 200, 300, 1.0, 0, 1, 0, 0)""",
            (f"placement-pdf-{project_id}", project_id, asset_id),
        )
        connection.commit()
    finally:
        connection.close()

    resp = client.get(f"/api/projects/{project_id}/export-pdf", headers=AUTH)
    assert resp.status_code == 200, resp.text
    assert resp.content.startswith(b"%PDF-")
    flat = _pdf_text(resp.content)
    assert "Meja konferensi" in flat or "Meja" in flat
    assert "RAB" in flat or "Total" in flat or "Total RAB" in flat


def test_prompt_enhancer_uses_project_preset_when_arg_empty():
    project_id = _create_project(lighting_preset="warm_boutique", light_intensity=0.9, light_warmth=0.7, light_ambience=0.4)
    resp = client.post(
        "/api/ai/enhance-prompt",
        json={"project_id": project_id, "prompt_raw": "meja kayu dengan lampu"},
        headers=AUTH,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["provider"] == "mock"
    assert "warm_boutique" in (data.get("context_brief") or "")
    assert "0.90" in (data.get("context_brief") or "")
    # prompt enhanced memuat detail preset aktif dari proyek
    assert "warm boutique" in data["prompt_enhanced"].lower() or "boutique" in data["prompt_enhanced"].lower()


def test_export_pdf_embeds_preview_image(tmp_path):
    project_id = _create_project()
    image_path = _make_png(tmp_path / "preview.png")

    project = Project(
        id=project_id,
        user_id="user@booth.ai",
        title="PDF Preview Test",
        booth_width_cm=300,
        booth_length_cm=300,
        booth_height_cm=250,
        booth_type="inline",
        lighting_preset="expo_daylight",
        light_intensity=1.4,
        light_warmth=0.3,
        light_ambience=0.7,
    )
    placements = [
        PlacementRow(
            placement_id="p1",
            asset_id="a1",
            asset_name="Lampu",
            asset_category="led",
            asset_image_url=None,
            pos_x_px=10,
            pos_y_px=20,
            width_px=100,
            height_px=50,
            z_index=1,
            estimated_unit_price=50000,
        )
    ]
    data = ProjectPdfData(
        project=project,
        placements=placements,
        rab_lines=[RabLineItem("Lantai", 100000), RabLineItem("Dinding", 50000)],
        rab_total=150000,
        preview_image_path=str(image_path),
    )
    pdf = build_project_pdf(data).getvalue()
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 1000
    assert _pdf_has_image(pdf)


