"""POST /projects/{id}/apply-reference: Kasus A/B/C non-destruktif.

  A. Tanpa MODEL_API_KEY -> 200 skipped_no_key, reference_id baru diterapkan,
     base_canvas_url dikosongkan (referensi mentah tampil bersih).
  B. Generate gagal      -> 200 failed, TANPA TULISAN: reference_id +
     base_canvas_url lama utuh.
  C. Sukses              -> 200 generated, reference_id + base_canvas_url baru.

Provider Meta AI selalu dimock (tanpa jaringan); kontrak HTTP-nya diuji di
test_meta_ai_image.py.
"""
from __future__ import annotations

import asyncio
import io
import uuid
from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CuratedReference, Project
from app.services import meta_ai_image
from app.services.meta_ai_image import MetaAIError, MetaImageResult


def _png_bytes(color=(90, 40, 140), size=(800, 600)) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _sync_session(db_path):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    return engine, Session(engine)


def _make_reference(db_path, suffix: str, with_file: bool) -> CuratedReference:
    """Sisipkan CuratedReference approved; tulis file bila diminta."""
    engine, session = _sync_session(db_path)
    try:
        image_url = f"/media/refs/apply-{suffix}.png"
        if with_file:
            refs_dir = Path(settings.storage_local_root) / "refs"
            refs_dir.mkdir(parents=True, exist_ok=True)
            (refs_dir / f"apply-{suffix}.png").write_bytes(_png_bytes())
        ref = CuratedReference(
            id=f"ref-apply-{suffix}",
            image_url=image_url,
            thumbnail_url=image_url,
            category_slug="tech_futuristic",
            style_tags='["tech_futuristic"]',
            color_palette='["#38bdf8"]',
            resolution="800x600",
            caption_text=f"Booth teknologi {suffix}",
            status="approved",
            used_for_training=False,
        )
        session.add(ref)
        session.commit()
        session.refresh(ref)
        session.expunge(ref)
        return ref
    finally:
        session.close()
        engine.dispose()


def _make_project(client, auth_headers, title: str) -> dict:
    response = client.post(
        "/api/projects",
        json={"title": title, "booth_width_cm": 300, "booth_length_cm": 600,
              "booth_height_cm": 250, "booth_type": "corner"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_project_canvas(db_path, project_id: str, reference_id: str | None, base_url: str | None) -> None:
    engine, session = _sync_session(db_path)
    try:
        project = session.get(Project, project_id)
        assert project is not None
        project.reference_id = reference_id
        project.base_canvas_url = base_url
        session.commit()
    finally:
        session.close()
        engine.dispose()


def _cleanup_project_and_refs(client, auth_headers, db_path, project_id: str, ref_ids: list[str]) -> None:
    client.delete(f"/api/projects/{project_id}", headers=auth_headers)
    engine, session = _sync_session(db_path)
    try:
        for ref_id in ref_ids:
            row = session.get(CuratedReference, ref_id)
            if row is not None:
                session.delete(row)
        session.commit()
    finally:
        session.close()
        engine.dispose()


# --------------------------------------------------------------------------- #
# Kasus A: tanpa kunci                                                        #
# --------------------------------------------------------------------------- #


def test_apply_reference_without_key_applies_raw_and_clears_base(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "")
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix, with_file=True)
    project = _make_project(client, auth_headers, f"Kasus A {suffix}")
    # Pra-kondisi: proyek punya base lama yang wajib dibersihkan.
    _set_project_canvas(db_path, project["id"], None, "/media/projects/lama/base.png")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "skipped_no_key"
        assert body["meta_ai_warning"]
        assert body["reference_id"] == ref.id
        assert body["base_canvas_url"] is None
        assert body["reference_image_url"] == ref.image_url
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [ref.id])


# --------------------------------------------------------------------------- #
# Kasus B: gagal -> kanvas lama utuh                                         #
# --------------------------------------------------------------------------- #


def test_apply_reference_failure_keeps_old_canvas_intact(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _boom(**kwargs):
        raise MetaAIError("meta-ai: /images/edits gagal (TimeoutException)")

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _boom)
    suffix = uuid.uuid4().hex[:8]
    old_ref = _make_reference(db_path, f"{suffix}-lama", with_file=True)
    new_ref = _make_reference(db_path, f"{suffix}-baru", with_file=True)
    project = _make_project(client, auth_headers, f"Kasus B {suffix}")
    old_base = "/media/projects/kasus-b/base-lama.png"
    _set_project_canvas(db_path, project["id"], old_ref.id, old_base)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": new_ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "failed"
        assert "tidak diubah" in (body["meta_ai_warning"] or "")
        # Kanvas lama 100% utuh.
        assert body["reference_id"] == old_ref.id
        assert body["base_canvas_url"] == old_base
        assert body["reference_image_url"] == old_ref.image_url
        # Verifikasi ganda langsung dari DB.
        engine, session = _sync_session(db_path)
        try:
            row = session.get(Project, project["id"])
            assert row is not None
            assert row.reference_id == old_ref.id
            assert row.base_canvas_url == old_base
        finally:
            session.close()
            engine.dispose()
    finally:
        _cleanup_project_and_refs(
            client, auth_headers, db_path, project["id"], [old_ref.id, new_ref.id]
        )


def test_apply_reference_missing_reference_file_keeps_old_canvas(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    calls = {"n": 0}

    async def _count(**kwargs):
        calls["n"] += 1
        raise AssertionError("provider tidak boleh dipanggil saat file hilang")

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _count)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix, with_file=False)  # file TIDAK ditulis
    project = _make_project(client, auth_headers, f"Kasus B2 {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "failed"
        assert body["reference_id"] is None
        assert body["base_canvas_url"] is None
        assert calls["n"] == 0
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [ref.id])


# --------------------------------------------------------------------------- #
# Kasus C: sukses                                                             #
# --------------------------------------------------------------------------- #


def test_apply_reference_success_sets_base_canvas(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    seen: dict = {}

    async def _fake_generate(**kwargs):
        seen.update(kwargs)
        return MetaImageResult(
            image_url="/media/projects/hasil/base.png",
            storage_key="projects/hasil/base.png",
            raw_payload_kind="b64_json",
            width=1024,
            height=768,
            render_time_ms=1200,
        )

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _fake_generate)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix, with_file=True)
    project = _make_project(client, auth_headers, f"Kasus C {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "generated"
        assert body["meta_ai_warning"] is None
        assert body["reference_id"] == ref.id
        assert body["base_canvas_url"] == "/media/projects/hasil/base.png"
        # Spek proyek + DNA referensi diteruskan ke provider.
        assert seen["booth_width_cm"] == 300
        assert seen["booth_length_cm"] == 600
        assert seen["booth_height_cm"] == 250
        assert seen["booth_type"] == "corner"
        assert seen["project_id"] == project["id"]
        assert seen["category_slug"] == "tech_futuristic"
        assert seen["reference_bytes"].startswith(b"\x89PNG")
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [ref.id])


def test_apply_reference_rejects_invalid_reference(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "")
    suffix = uuid.uuid4().hex[:8]
    project = _make_project(client, auth_headers, f"Validasi {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": "tidak-ada"},
            headers=auth_headers,
        )
        assert response.status_code == 400
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [])


# --------------------------------------------------------------------------- #
# Kasus B tahap-spesifik: Tahap 1 vs Tahap 2                                 #
# --------------------------------------------------------------------------- #


def _run_stage_failure(client, auth_headers, monkeypatch, db_path, pass_no: int, label: str):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fail_at_stage(**kwargs):
        raise MetaAIError(f"meta-ai: tahap {pass_no} gagal", pass_no=pass_no)

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _fail_at_stage)
    suffix = uuid.uuid4().hex[:8]
    old_ref = _make_reference(db_path, f"{suffix}-lama", with_file=True)
    new_ref = _make_reference(db_path, f"{suffix}-baru", with_file=True)
    project = _make_project(client, auth_headers, f"{label} {suffix}")
    old_base = f"/media/projects/stage-{pass_no}/base-lama.png"
    _set_project_canvas(db_path, project["id"], old_ref.id, old_base)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": new_ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "failed"
        assert f"Tahap {pass_no}" in (body["meta_ai_warning"] or "")
        assert "tidak diubah" in (body["meta_ai_warning"] or "")
        # Kanvas lama 100% utuh.
        assert body["reference_id"] == old_ref.id
        assert body["base_canvas_url"] == old_base
        engine, session = _sync_session(db_path)
        try:
            row = session.get(Project, project["id"])
            assert row is not None
            assert row.reference_id == old_ref.id
            assert row.base_canvas_url == old_base
        finally:
            session.close()
            engine.dispose()
    finally:
        _cleanup_project_and_refs(
            client, auth_headers, db_path, project["id"], [old_ref.id, new_ref.id]
        )


def test_apply_reference_pass1_failure_warns_stage1(
    client, auth_headers, monkeypatch, db_path
):
    _run_stage_failure(client, auth_headers, monkeypatch, db_path, 1, "Tahap1")


def test_apply_reference_pass2_failure_warns_stage2(
    client, auth_headers, monkeypatch, db_path
):
    _run_stage_failure(client, auth_headers, monkeypatch, db_path, 2, "Tahap2")


def test_apply_reference_text_fallback_warns_explicitly(
    client, auth_headers, monkeypatch, db_path
):
    """Hasil text-only tetap generated TAPI warning mode-teks wajib muncul."""
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fake_generate(**kwargs):
        return MetaImageResult(
            image_url="/media/projects/hasil/base.png",
            storage_key="projects/hasil/base.png",
            raw_payload_kind="b64_json",
            used_text_fallback=True,
        )

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _fake_generate)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix, with_file=True)
    project = _make_project(client, auth_headers, f"Fallback {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "generated"
        assert body["base_canvas_url"] == "/media/projects/hasil/base.png"
        assert "mode teks" in (body["meta_ai_warning"] or "")
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [ref.id])


def test_apply_reference_partial_saves_pass1_with_warning(
    client, auth_headers, monkeypatch, db_path
):
    """Mode both + Tahap 2 gagal: status partial, kanvas Tahap 1 tersimpan."""
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fake_partial(**kwargs):
        return MetaImageResult(
            image_url="/media/projects/parsial/base-tahap1.png",
            storage_key="projects/parsial/base-tahap1.png",
            raw_payload_kind="b64_json",
            partial_pass1_fallback=True,
        )

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _fake_partial)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix, with_file=True)
    project = _make_project(client, auth_headers, f"Parsial {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta_ai_status"] == "partial"
        assert "Tahap 2 gagal" in (body["meta_ai_warning"] or "")
        assert "Tahap 1" in (body["meta_ai_warning"] or "")
        assert body["reference_id"] == ref.id
        assert body["base_canvas_url"] == "/media/projects/parsial/base-tahap1.png"
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [ref.id])


def test_apply_reference_mode_passthrough_default_and_explicit(
    client, auth_headers, monkeypatch, db_path
):
    """Mode default 'both' bila dihilangkan; 'empty'/'front' diteruskan utuh."""
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    seen: list = []

    async def _capture(**kwargs):
        seen.append(kwargs.get("mode"))
        return MetaImageResult(
            image_url="/media/projects/mode/base.png",
            storage_key="projects/mode/base.png",
            raw_payload_kind="b64_json",
        )

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _capture)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix, with_file=True)
    project = _make_project(client, auth_headers, f"Mode {suffix}")
    try:
        for payload, expected in (
            ({"reference_id": ref.id}, "both"),
            ({"reference_id": ref.id, "mode": "empty"}, "empty"),
            ({"reference_id": ref.id, "mode": "front"}, "front"),
        ):
            response = client.post(
                f"/api/projects/{project['id']}/apply-reference",
                json=payload,
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
        assert seen == ["both", "empty", "front"]
        bad = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id, "mode": "diagonal"},
            headers=auth_headers,
        )
        assert bad.status_code == 422
    finally:
        _cleanup_project_and_refs(client, auth_headers, db_path, project["id"], [ref.id])
