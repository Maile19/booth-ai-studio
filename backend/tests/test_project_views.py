"""4-view multi-viewport: helpers `project_views`, prompt/render view, endpoint.

  * Helper murni: default/coerce/ensure/sync/reset/ordering/cache-buster,
    termasuk sintesis legacy (base -> master front) dan merge blob yang
    melestarikan kunci lain (`placements`, `spatial_positions`).
  * `build_view_render_prompt`: 4 kamera, dimensi, custom prompt; TANPA
    injeksi metadata katalog.
  * `generate_view_render`: validasi + satu-pass MockTransport + persist
    `views/{view}/`.
  * `POST /projects/{id}/views/{view}/render`: validasi view, no-key,
    tanpa referensi, sukses (URL+?v=, prompt tersimpan, master ikut
    menyegarkan base), gagal/fallback (TANPA TULISAN).
  * `apply-reference`: sinkron master deterministik (front/both->front,
    empty/parsial->angle, skipped->reset ready).
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import uuid
from pathlib import Path

import httpx
import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CuratedReference, Project
from app.services import meta_ai_image, project_views
from app.services.meta_ai_image import (
    MetaAIError,
    MetaImageResult,
    build_view_render_prompt,
    generate_view_render,
    sanitize_view_prompt,
)


def _png_bytes(color=(90, 40, 140), size=(800, 600)) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _run(coro):
    return asyncio.run(coro)


def _sync_session(db_path):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    return engine, Session(engine)


def _make_project(client, auth_headers, title: str) -> dict:
    response = client.post(
        "/api/projects",
        json={"title": title, "booth_width_cm": 300, "booth_length_cm": 600,
              "booth_height_cm": 250, "booth_type": "corner"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _write_view_file(suffix: str, color=(60, 120, 200)) -> str:
    """Tulis PNG view master ke storage lokal; kembalikan URL /media."""
    refs_dir = Path(settings.storage_local_root) / "viewrefs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    name = f"master-{suffix}.png"
    (refs_dir / name).write_bytes(_png_bytes(color=color))
    return f"/media/viewrefs/{name}"


def _set_project_state(db_path, project_id, *, base_url=None, blob=None):
    engine, session = _sync_session(db_path)
    try:
        project = session.get(Project, project_id)
        assert project is not None
        project.base_canvas_url = base_url
        project.canvas_json_state = blob
        session.commit()
    finally:
        session.close()
        engine.dispose()


def _read_project(db_path, project_id) -> Project:
    engine, session = _sync_session(db_path)
    try:
        project = session.get(Project, project_id)
        assert project is not None
        session.expunge(project)
        return project
    finally:
        session.close()
        engine.dispose()


# --------------------------------------------------------------------------- #
# Helper project_views                                                        #
# --------------------------------------------------------------------------- #


def test_default_views_blank():
    views = project_views.default_views()
    assert set(views) == {"front", "angle", "side", "top"}
    for entry in views.values():
        assert entry == {
            "status": "ready", "base_image_url": None, "prompt": "",
            "is_master": False, "updated_at": None,
        }


def test_default_views_master_rendered():
    views = project_views.default_views(
        master="angle", base_image_url="/media/x.png", updated_at="t"
    )
    assert views["angle"]["status"] == "rendered"
    assert views["angle"]["is_master"] is True
    assert views["angle"]["base_image_url"] == "/media/x.png"
    assert views["front"]["status"] == "ready"
    with pytest.raises(ValueError):
        project_views.default_views(master="orbit")


def test_coerce_views_repairs_garbage():
    views = project_views.coerce_views({
        "front": {"status": "rendered", "base_image_url": "/media/f.png", "is_master": True},
        "angle": {"status": "bogus", "base_image_url": 123, "prompt": None, "is_master": True},
        "nope": {"status": "rendered"},
    })
    assert views["front"]["status"] == "rendered"
    assert views["front"]["is_master"] is True
    # Master ganda -> hanya front yang menang; status rusak -> ready.
    assert views["angle"] == {
        "status": "ready", "base_image_url": None, "prompt": "",
        "is_master": False, "updated_at": None,
    }
    assert "nope" not in views
    # Input non-dict tidak pernah raise.
    assert project_views.coerce_views(None)["top"]["status"] == "ready"
    assert project_views.coerce_views("rusak")["top"]["status"] == "ready"


def test_ensure_views_legacy_with_base_becomes_front_master():
    views = project_views.ensure_views_state(
        None, base_canvas_url="/media/old/base.png"
    )
    assert views["front"]["status"] == "rendered"
    assert views["front"]["is_master"] is True
    assert views["front"]["base_image_url"] == "/media/old/base.png"
    assert all(views[v]["status"] == "ready" for v in ("angle", "side", "top"))


def test_ensure_views_legacy_without_base_all_ready():
    views = project_views.ensure_views_state("bukan json", base_canvas_url=None)
    assert all(v["status"] == "ready" for v in views.values())
    assert project_views.get_master_view(views) is None


def test_ensure_views_existing_state_is_source_of_truth():
    blob = json.dumps({
        "version": 1,
        "views": project_views.sync_master_view(
            master_view="angle", base_image_url="/media/angle.png"
        ),
    })
    views = project_views.ensure_views_state(blob, base_canvas_url="/media/other.png")
    assert project_views.get_master_view(views) == "angle"
    assert views["angle"]["base_image_url"] == "/media/angle.png"


def test_sync_master_resets_other_three():
    views = project_views.sync_master_view(
        master_view="side", base_image_url="/media/s.png"
    )
    assert views["side"]["status"] == "rendered"
    assert views["side"]["is_master"] is True
    assert views["side"]["updated_at"]
    for other in ("front", "angle", "top"):
        assert views[other]["status"] == "ready"
        assert views[other]["base_image_url"] is None
        assert views[other]["is_master"] is False
    with pytest.raises(ValueError):
        project_views.sync_master_view(master_view="orbit", base_image_url="x")


def test_write_views_blob_preserves_other_keys():
    raw = json.dumps({"version": 1, "placements": [{"id": "p1"}],
                      "spatial_positions": {"p1": {"x": 0.5, "y": 0, "z": 0.5}}})
    views = project_views.default_views(master="front", base_image_url="/media/f.png")
    merged = json.loads(project_views.write_views_blob(raw, views))
    assert merged["version"] == 1
    assert merged["placements"] == [{"id": "p1"}]
    assert merged["spatial_positions"] == {"p1": {"x": 0.5, "y": 0, "z": 0.5}}
    assert merged["views"]["front"]["is_master"] is True


def test_ordered_rendered_master_first():
    views = project_views.default_views()
    views["side"] = {**views["side"], "status": "rendered", "base_image_url": "/media/s.png"}
    views["angle"] = {**views["angle"], "status": "rendered",
                       "base_image_url": "/media/a.png", "is_master": True}
    assert project_views.ordered_rendered_views(views) == ["angle", "side"]
    # Rendered tanpa URL tidak ikut (rusak).
    views["top"] = {**views["top"], "status": "rendered", "base_image_url": None}
    assert project_views.ordered_rendered_views(views) == ["angle", "side"]


def test_strip_cache_buster():
    assert project_views.strip_cache_buster("/media/a.png?v=123") == "/media/a.png"
    assert project_views.strip_cache_buster("/media/a.png") == "/media/a.png"
    assert project_views.strip_cache_buster(None) is None


# --------------------------------------------------------------------------- #
# Prompt + sanitize view                                                      #
# --------------------------------------------------------------------------- #


def test_sanitize_view_prompt_collapses_and_caps():
    assert sanitize_view_prompt(None) == ""
    assert sanitize_view_prompt("  tambah   lampu\n hangat ") == "tambah lampu hangat"
    assert len(sanitize_view_prompt("x" * 5000)) == 1000


@pytest.mark.parametrize("view,camera", [
    ("front", "straight-on eye-level front elevation"),
    ("angle", "three-quarter corner perspective"),
    ("side", "lateral side elevation"),
    ("top", "bird's-eye top-down floorplan"),
])
def test_build_view_render_prompt_camera_and_specs(view, camera):
    prompt = build_view_render_prompt(
        view=view, booth_width_cm=300, booth_length_cm=600,
        booth_height_cm=250, booth_type="corner", ref_count=2,
    )
    assert camera in prompt
    assert "300cm wide x 600cm deep x 250cm high" in prompt
    assert "open on the front and one side" in prompt
    assert "2 rendered views" in prompt
    assert "first image" in prompt
    # Kunci preservasi + larangan natural selalu ada.
    assert "Do not redesign" in prompt
    assert "no text, no watermark" in prompt


def test_build_view_render_prompt_custom_and_singular():
    prompt = build_view_render_prompt(
        view="top", booth_width_cm=300, booth_length_cm=300,
        booth_height_cm=250, booth_type="island",
        custom_prompt="  lantai  kayu muda ", ref_count=1,
    )
    assert "one rendered view" in prompt
    assert "Additional direction: lantai kayu muda." in prompt
    with pytest.raises(MetaAIError):
        build_view_render_prompt(
            view="orbit", booth_width_cm=1, booth_length_cm=1,
            booth_height_cm=1, booth_type="inline",
        )


# --------------------------------------------------------------------------- #
# generate_view_render (MockTransport)                                        #
# --------------------------------------------------------------------------- #


def _view_kwargs(**over):
    base = dict(
        reference_pngs=[_png_bytes()],
        view="side",
        project_id="proj-view",
        booth_width_cm=300,
        booth_length_cm=600,
        booth_height_cm=250,
        booth_type="corner",
    )
    base.update(over)
    return base


def test_generate_view_render_validates(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    with pytest.raises(MetaAIError):
        _run(generate_view_render(**_view_kwargs(view="orbit")))
    with pytest.raises(MetaAIError):
        _run(generate_view_render(**_view_kwargs(reference_pngs=[])))
    monkeypatch.setattr(settings, "model_api_key", "")
    with pytest.raises(MetaAIError):
        _run(generate_view_render(**_view_kwargs()))


def test_generate_view_render_single_pass_persists_to_views_prefix(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    # Warna output IDENTIK dengan referensi agar similarity gate lolos (1.0).
    out_png = _png_bytes(color=(90, 40, 140), size=(1024, 768))
    seen: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/v1/images/edits"
        return httpx.Response(200, json={"data": [{"b64_json": _b64(out_png)}]})

    result = _run(generate_view_render(
        **_view_kwargs(custom_prompt="lebih terang"),
        transport=httpx.MockTransport(_handler),
    ))
    assert len(seen) == 1
    assert result.used_text_fallback is False
    assert result.storage_key.startswith("projects/proj-view/views/side/")
    assert result.image_url.startswith("/media/projects/proj-view/views/side/")
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.is_file()
    assert stored.read_bytes() == out_png
    # Prompt multipart memuat kamera side + catatan kustom.
    body = seen[0].read().decode("utf-8", "replace")
    assert "lateral side elevation" in body
    assert "lebih terang" in body


# --------------------------------------------------------------------------- #
# Endpoint views/render                                                       #
# --------------------------------------------------------------------------- #


def test_render_view_rejects_unknown_view(client, auth_headers, db_path):
    project = _make_project(client, auth_headers, "View unknown")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/orbit/render",
            json={"prompt": "x"}, headers=auth_headers,
        )
        assert response.status_code == 422, response.text
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


def test_render_view_without_key_writes_nothing(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(settings, "model_api_key", "")
    suffix = uuid.uuid4().hex[:8]
    project = _make_project(client, auth_headers, f"View nokey {suffix}")
    master_url = _write_view_file(suffix)
    blob = json.dumps({"version": 1, "views": project_views.sync_master_view(
        master_view="angle", base_image_url=master_url)})
    _set_project_state(db_path, project["id"], base_url=master_url, blob=blob)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/front/render",
            json={}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is False
        assert "belum dikonfigurasi" in body["error"]
        row = _read_project(db_path, project["id"])
        assert json.loads(row.canvas_json_state or "{}")["views"]["front"]["status"] == "ready"
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


def test_render_view_without_rendered_reference_fails_cleanly(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    project = _make_project(client, auth_headers, "View noref")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/top/render",
            json={}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is False
        assert "Belum ada view ter-render" in body["error"]
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


def test_render_view_success_marks_rendered_with_cache_buster(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    seen: dict = {}

    async def _fake_render(**kwargs):
        seen.update(kwargs)
        return MetaImageResult(
            image_url="/media/projects/hasil/views/front/x.png",
            storage_key="projects/hasil/views/front/x.png",
            raw_payload_kind="b64_json", width=1792, height=1024,
            render_time_ms=900,
        )

    monkeypatch.setattr(meta_ai_image, "generate_view_render", _fake_render)
    suffix = uuid.uuid4().hex[:8]
    project = _make_project(client, auth_headers, f"View ok {suffix}")
    master_url = _write_view_file(suffix)
    blob = json.dumps({"version": 1, "placements": [{"id": "p1"}], "views":
                       project_views.sync_master_view(
                           master_view="angle", base_image_url=master_url)})
    _set_project_state(db_path, project["id"], base_url=master_url, blob=blob)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/front/render",
            json={"prompt": "  lebih  terang "}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert body["view"] == "front"
        entry = body["views"]["front"]
        assert entry["status"] == "rendered"
        assert entry["base_image_url"].startswith("/media/projects/hasil/views/front/x.png?v=")
        assert entry["prompt"] == "lebih terang"
        assert entry["updated_at"]
        # Master angle utuh; base (milik master) tidak berubah saat render non-master.
        assert body["views"]["angle"]["base_image_url"] == master_url
        assert body["base_canvas_url"] == master_url
        # Master PNG dikirim PERTAMA sebagai jangkar gate.
        assert len(seen["reference_pngs"]) == 1
        assert seen["reference_pngs"][0].startswith(b"\x89PNG")
        assert seen["custom_prompt"] == "lebih terang"
        # Blob lain (placements) lestari.
        row = _read_project(db_path, project["id"])
        assert json.loads(row.canvas_json_state or "{}")["placements"] == [{"id": "p1"}]
        assert row.base_canvas_url == master_url
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


def test_render_view_master_rerender_refreshes_base_canvas(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fake_render(**kwargs):
        return MetaImageResult(
            image_url="/media/projects/hasil/views/angle/y.png",
            storage_key="projects/hasil/views/angle/y.png",
            raw_payload_kind="b64_json",
        )

    monkeypatch.setattr(meta_ai_image, "generate_view_render", _fake_render)
    suffix = uuid.uuid4().hex[:8]
    project = _make_project(client, auth_headers, f"View master {suffix}")
    master_url = _write_view_file(suffix)
    blob = json.dumps({"views": project_views.sync_master_view(
        master_view="angle", base_image_url=master_url)})
    _set_project_state(db_path, project["id"], base_url=master_url, blob=blob)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/angle/render",
            json={}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        # Re-render master ikut menyegarkan base kanvas (tanpa ?v=).
        assert body["base_canvas_url"] == "/media/projects/hasil/views/angle/y.png"
        assert body["views"]["angle"]["base_image_url"].startswith(
            "/media/projects/hasil/views/angle/y.png?v=")
        assert body["views"]["angle"]["is_master"] is True
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


def test_render_view_failure_keeps_old_state_intact(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _boom(**kwargs):
        raise MetaAIError("meta-ai: /images/edits gagal (TimeoutException)")

    monkeypatch.setattr(meta_ai_image, "generate_view_render", _boom)
    suffix = uuid.uuid4().hex[:8]
    project = _make_project(client, auth_headers, f"View gagal {suffix}")
    master_url = _write_view_file(suffix)
    old_side = "/media/projects/lama/side.png"
    views = project_views.sync_master_view(master_view="angle", base_image_url=master_url)
    views["side"] = {"status": "rendered", "base_image_url": old_side,
                     "prompt": "lama", "is_master": False, "updated_at": "t"}
    blob = json.dumps({"views": views})
    _set_project_state(db_path, project["id"], base_url=master_url, blob=blob)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/side/render",
            json={"prompt": "baru"}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is False
        assert "tidak diubah" in body["error"]
        row = _read_project(db_path, project["id"])
        kept = json.loads(row.canvas_json_state or "{}")["views"]
        assert kept["side"]["base_image_url"] == old_side
        assert kept["side"]["prompt"] == "lama"
        assert row.base_canvas_url == master_url
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


def test_render_view_text_fallback_rejected_without_write(
    client, auth_headers, monkeypatch, db_path
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fake_fallback(**kwargs):
        return MetaImageResult(
            image_url="/media/projects/hasil/views/top/z.png",
            storage_key="projects/hasil/views/top/z.png",
            raw_payload_kind="b64_json", used_text_fallback=True,
        )

    monkeypatch.setattr(meta_ai_image, "generate_view_render", _fake_fallback)
    suffix = uuid.uuid4().hex[:8]
    project = _make_project(client, auth_headers, f"View fallback {suffix}")
    master_url = _write_view_file(suffix)
    blob = json.dumps({"views": project_views.sync_master_view(
        master_view="angle", base_image_url=master_url)})
    _set_project_state(db_path, project["id"], base_url=master_url, blob=blob)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/views/top/render",
            json={}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is False
        assert "tidak diubah" in body["error"]
        row = _read_project(db_path, project["id"])
        assert json.loads(row.canvas_json_state or "{}")["views"]["top"]["status"] == "ready"
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)


# --------------------------------------------------------------------------- #
# apply-reference: sinkron master deterministik                               #
# --------------------------------------------------------------------------- #


def _make_reference(db_path, suffix: str) -> CuratedReference:
    refs_dir = Path(settings.storage_local_root) / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    (refs_dir / f"apply-view-{suffix}.png").write_bytes(_png_bytes())
    engine, session = _sync_session(db_path)
    try:
        ref = CuratedReference(
            id=f"ref-apply-view-{suffix}",
            image_url=f"/media/refs/apply-view-{suffix}.png",
            thumbnail_url=f"/media/refs/apply-view-{suffix}.png",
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


@pytest.mark.parametrize("mode,master", [("both", "front"), ("front", "front"), ("empty", "angle")])
def test_apply_reference_syncs_master_view(
    client, auth_headers, monkeypatch, db_path, mode, master
):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fake_generate(**kwargs):
        return MetaImageResult(
            image_url="/media/projects/apply/base.png",
            storage_key="projects/apply/base.png",
            raw_payload_kind="b64_json",
        )

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _fake_generate)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix)
    project = _make_project(client, auth_headers, f"Apply master {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id, "mode": mode}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["meta_ai_status"] == "generated"
        row = _read_project(db_path, project["id"])
        views = json.loads(row.canvas_json_state or "{}")["views"]
        assert views[master]["is_master"] is True
        assert views[master]["status"] == "rendered"
        assert views[master]["base_image_url"] == "/media/projects/apply/base.png"
        for other in ("front", "angle", "side", "top"):
            if other != master:
                assert views[other]["status"] == "ready"
                assert views[other]["base_image_url"] is None
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)
        engine, session = _sync_session(db_path)
        try:
            row = session.get(CuratedReference, ref.id)
            if row is not None:
                session.delete(row)
            session.commit()
        finally:
            session.close()
            engine.dispose()


def test_apply_reference_partial_sets_angle_master(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(settings, "model_api_key", "test-key")

    async def _fake_partial(**kwargs):
        return MetaImageResult(
            image_url="/media/projects/apply/pass1.png",
            storage_key="projects/apply/pass1.png",
            raw_payload_kind="b64_json",
            partial_pass1_fallback=True,
        )

    monkeypatch.setattr(meta_ai_image, "generate_empty_booth", _fake_partial)
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix)
    project = _make_project(client, auth_headers, f"Apply parsial {suffix}")
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id, "mode": "both"}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["meta_ai_status"] == "partial"
        row = _read_project(db_path, project["id"])
        views = json.loads(row.canvas_json_state or "{}")["views"]
        # Output parsial = Tahap 1 sudut asli -> master angle.
        assert views["angle"]["is_master"] is True
        assert views["angle"]["base_image_url"] == "/media/projects/apply/pass1.png"
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)
        engine, session = _sync_session(db_path)
        try:
            row = session.get(CuratedReference, ref.id)
            if row is not None:
                session.delete(row)
            session.commit()
        finally:
            session.close()
            engine.dispose()


def test_apply_reference_skipped_resets_views_ready(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(settings, "model_api_key", "")
    suffix = uuid.uuid4().hex[:8]
    ref = _make_reference(db_path, suffix)
    project = _make_project(client, auth_headers, f"Apply skipped {suffix}")
    stale = json.dumps({"views": project_views.sync_master_view(
        master_view="front", base_image_url="/media/stale.png")})
    _set_project_state(db_path, project["id"], base_url="/media/stale.png", blob=stale)
    try:
        response = client.post(
            f"/api/projects/{project['id']}/apply-reference",
            json={"reference_id": ref.id}, headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["meta_ai_status"] == "skipped_no_key"
        row = _read_project(db_path, project["id"])
        views = json.loads(row.canvas_json_state or "{}")["views"]
        assert all(v["status"] == "ready" for v in views.values())
        assert project_views.get_master_view(views) is None
    finally:
        client.delete(f"/api/projects/{project['id']}", headers=auth_headers)
        engine, session = _sync_session(db_path)
        try:
            row = session.get(CuratedReference, ref.id)
            if row is not None:
                session.delete(row)
            session.commit()
        finally:
            session.close()
            engine.dispose()
