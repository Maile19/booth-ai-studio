"""Integrasi backend untuk Konsol Admin Referensi (Phase 3D).

Cakupan:
  * GET /api/admin/references 200 + shape kaya (tanpa Literal legacy).
  * PATCH menerima category_slugs list maupun JSON string + canonical slug baru.
  * GET /api/references/{id} approved 200 / unknown 404.
  * Harvest keyword/all-styles dan ingest URL mengeksekusi job + counter nyata
    (layanan eksternal dimock; proses DB/Pillow/callback nyata).
  * Upload mematuhi auto_approve dan ambil kualitas 6/10.
  * Reclassify memakai hasil classifier (bukan hardcode approved).
  * Job gagal menulis traceback ke error_log.
"""
from __future__ import annotations

import asyncio
import io
import json
import time
import uuid
from datetime import datetime

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from app.db.models import CuratedReference, ReferenceCategory, ReferenceHarvestJob
from app.db.session import AsyncSessionLocal
from app.services import reference_harvester
from app.services.reference_jobs import run_reference_job


def _png_bytes(color=(30, 120, 90), size=(800, 600), variant: int = 0) -> bytes:
    """PNG pola berbeda: dHash solid color identik, jadi bentuk wajib bervariasi."""
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    if variant % 3 == 0:
        draw.rectangle(
            [size[0] // 5, size[1] // 5, size[0] * 4 // 5, size[1] // 2],
            fill=(255, 255, 255),
        )
    elif variant % 3 == 1:
        draw.ellipse(
            [size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4],
            fill=(255, 255, 255),
        )
    else:
        draw.polygon(
            [
                (size[0] // 2, size[1] // 5),
                (size[0] * 4 // 5, size[1] * 4 // 5),
                (size[0] // 5, size[1] * 4 // 5),
            ],
            fill=(255, 255, 255),
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def temp_reference(db_path):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    ref_id = f"ref-test-{uuid.uuid4().hex[:8]}"
    now = datetime.utcnow()
    with Session(engine) as session:
        # Kategori style aktif agar resolver primary deterministic (tech-minimalist
        # pertama dalam daftar, bukan eco_wood yang baru tersimpan).
        session.add(
            ReferenceCategory(
                slug="tech-minimalist",
                name="Tech Minimalist",
                name_id="Tech Minimalist",
                dimension="style",
                sort_order=50,
            )
        )
        session.add(
            CuratedReference(
                id=ref_id,
                image_url="/media/refs/test.png",
                thumbnail_url="/media/refs/test.png",
                category_slug="tech-minimalist",
                style_tags=json.dumps(["tech-minimalist"]),
                color_palette="[]",
                resolution="800x600",
                caption_text="Referensi uji moderasi",
                status="approved",
                used_for_training=False,
                category_slugs=json.dumps(["tech-minimalist"]),
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    try:
        yield ref_id
    finally:
        with Session(engine) as session:
            session.execute(delete(ReferenceCategory).where(ReferenceCategory.slug == "tech-minimalist"))
            session.execute(delete(CuratedReference).where(CuratedReference.id == ref_id))
            session.commit()
        engine.dispose()


def _wait_for_job(client, headers, job_id: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    job: dict | None = None
    while time.time() < deadline:
        response = client.get(f"/api/admin/references/harvest-jobs/{job_id}", headers=headers)
        if response.status_code == 200:
            job = response.json()
            if job["status"] in ("completed", "failed"):
                return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} tidak selesai: {job}")


def test_admin_references_200_canonical_shape(client, admin_headers):
    response = client.get("/api/admin/references?limit=200", headers=admin_headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert isinstance(data, dict)
    assert data["total"] >= 3
    assert data["page"] == 1
    assert data["page_size"] == 200
    assert data["total_pages"] >= 1
    assert data["has_prev"] is False
    assert set(data["counts"]) == {"all", "pending", "approved", "rejected"}
    assert data["counts"]["all"] >= 3
    assert len(data["items"]) >= 3
    for item in data["items"]:
        assert item["category_slug"]
        assert isinstance(item["category_slugs"], list)
        assert item["thumbnail_url"]
        assert "updated_at" in item


def test_admin_references_filters_and_pagination(client, admin_headers):
    all_data = client.get("/api/admin/references?limit=200", headers=admin_headers).json()
    assert all_data["total"] >= 3

    approved = client.get("/api/admin/references?status=approved", headers=admin_headers).json()
    assert approved["total"] == all_data["total"]
    pending = client.get("/api/admin/references?status=pending", headers=admin_headers).json()
    assert pending["items"] == []
    assert pending["total"] == 0

    searched = client.get("/api/admin/references?q=teknis", headers=admin_headers).json()
    assert searched["total"] >= 3

    page_two = client.get(
        "/api/admin/references?limit=2&page=2", headers=admin_headers
    ).json()
    assert 0 < len(page_two["items"]) <= 2
    assert page_two["page"] == 2
    assert page_two["has_prev"] is True


@pytest.fixture
def bulk_marker_rows(db_path):
    """65 baris caption unik untuk uji slicing multi-halaman (>60)."""
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    marker = f"pagetest-{uuid.uuid4().hex[:8]}"
    now = datetime.utcnow()
    with Session(engine) as session:
        for index in range(65):
            session.add(
                CuratedReference(
                    id=f"{marker}-{index:03d}",
                    image_url=f"/media/refs/{marker}-{index}.png",
                    category_slug="eco_wood",
                    style_tags='["eco_wood"]',
                    color_palette="[]",
                    resolution="800x600",
                    caption_text=f"{marker} booth {index}",
                    status="approved",
                    used_for_training=False,
                    category_slugs='["eco_wood"]',
                    created_at=now,
                    updated_at=now,
                )
            )
        session.commit()
    try:
        yield marker
    finally:
        with Session(engine) as session:
            session.execute(
                delete(CuratedReference).where(CuratedReference.caption_text.like(f"{marker}%"))
            )
            session.commit()
        engine.dispose()


def test_admin_references_multi_page_slicing_over_60(client, admin_headers, bulk_marker_rows):
    """65 baris marker: 3 halaman limit=25 tanpa overlap/duplikat/lompat."""
    seen: list[str] = []
    for page in (1, 2, 3):
        data = client.get(
            f"/api/admin/references?q={bulk_marker_rows}&limit=25&page={page}",
            headers=admin_headers,
        ).json()
        assert data["total"] == 65
        assert data["total_pages"] == 3
        seen.extend(item["id"] for item in data["items"])
    assert len(seen) == 65
    assert len(set(seen)) == 65
    first = client.get(
        f"/api/admin/references?q={bulk_marker_rows}&limit=25&page=1", headers=admin_headers
    ).json()
    assert first["has_prev"] is False
    assert first["has_next"] is True
    last = client.get(
        f"/api/admin/references?q={bulk_marker_rows}&limit=25&page=3", headers=admin_headers
    ).json()
    assert len(last["items"]) == 15
    assert last["has_next"] is False
    assert last["has_prev"] is True


def test_admin_references_deterministic_order_same_second(client, admin_headers, bulk_marker_rows):
    """Baris satu detik sama: urutan identik lintas request (tie-break id DESC)."""
    first = client.get(
        f"/api/admin/references?q={bulk_marker_rows}&limit=65", headers=admin_headers
    ).json()["items"]
    second = client.get(
        f"/api/admin/references?q={bulk_marker_rows}&limit=65", headers=admin_headers
    ).json()["items"]
    assert [item["id"] for item in first] == [item["id"] for item in second]
    assert [item["id"] for item in first] == sorted(
        (item["id"] for item in first), reverse=True
    )


def test_admin_references_global_counts_stable_across_pages(client, admin_headers):
    """counts global konsisten di halaman mana pun; total mengikuti filter."""
    page_one = client.get("/api/admin/references?limit=2&page=1", headers=admin_headers).json()
    page_two = client.get("/api/admin/references?limit=2&page=2", headers=admin_headers).json()
    assert page_one["counts"] == page_two["counts"]
    assert page_one["counts"]["all"] == page_one["total"]
    filtered = client.get(
        "/api/admin/references?status=approved&limit=2", headers=admin_headers
    ).json()
    assert filtered["total"] == filtered["counts"]["approved"]


def test_admin_references_empty_result_meta(client, admin_headers):
    """Filter tanpa hasil: items kosong + metadata nol yang bersih."""
    data = client.get(
        "/api/admin/references?q=zzz-tidak-ada-kecocokan-zzz", headers=admin_headers
    ).json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["total_pages"] == 0
    assert data["has_next"] is False
    assert data["has_prev"] is False


def test_admin_references_out_of_range_page(client, admin_headers):
    """Halaman jauh: items kosong tetapi total/counts tetap akurat."""
    data = client.get("/api/admin/references?limit=10&page=9999", headers=admin_headers).json()
    assert data["items"] == []
    assert data["total"] >= 3
    assert data["page"] == 9999
    assert data["has_next"] is False
    assert data["has_prev"] is True


def test_admin_patch_category_slugs_list_json_and_canonical_slug(
    client, admin_headers, temp_reference
):
    ref_id = temp_reference
    response = client.patch(
        f"/api/admin/references/{ref_id}",
        json={
            "caption_text": "Blueprint uji",
            "status": "pending",
            "lighting_profile": "soft window",
            "prompt_blueprint": "boh kayu, lighting soft, layout modular",
            "category_slugs": ["eco_wood", "tech-minimalist"],
        },
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["category_slugs"] == ["eco_wood", "tech-minimalist"]
    assert body["category_slug"] == "eco_wood"  # slug style aktif, bukan Literal lama
    assert body["caption_text"] == "Blueprint uji"
    assert body["status"] == "pending"
    assert body["lighting_profile"] == "soft window"
    assert body["prompt_blueprint"] == "boh kayu, lighting soft, layout modular"

    # JSON string (format yang dikirim frontend 3C-2) juga diterima.
    response_two = client.patch(
        f"/api/admin/references/{ref_id}",
        json={"category_slugs": '["tech-minimalist","eco_wood"]'},
        headers=admin_headers,
    )
    assert response_two.status_code == 200, response_two.text
    body_two = response_two.json()
    assert body_two["category_slugs"] == ["tech-minimalist", "eco_wood"]
    assert body_two["category_slug"] == "tech-minimalist"

    empty = client.patch(
        f"/api/admin/references/{ref_id}",
        json={"category_slugs": []},
        headers=admin_headers,
    )
    assert empty.status_code == 422


def test_public_reference_detail_approved_and_404(client):
    response = client.get("/api/references/ref-1")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "ref-1"
    assert body["status"] == "approved"
    assert body["category_slugs"] == ["tech-minimalist"]
    assert client.get("/api/references/ref-not-exist").status_code == 404


def test_harvest_keywords_runs_job_and_updates_counters(client, admin_headers, monkeypatch):
    async def fake_harvest(
        keyword,
        count,
        *,
        auto_approve=True,
        auto_classify=False,
        style_hint=None,
        on_candidate=None,
    ):
        async with AsyncSessionLocal() as db:
            slug = style_hint or "eco_wood"
            ref = CuratedReference(
                id=f"job-keyword-{uuid.uuid4().hex[:8]}",
                image_url="/media/job/keyword.png",
                thumbnail_url="/media/job/keyword.png",
                category_slug=slug,
                style_tags=json.dumps([slug]),
                color_palette="[]",
                resolution="800x600",
                caption_text=keyword,
                status="approved" if auto_approve else "pending",
                used_for_training=False,
                category_slugs=json.dumps([slug]),
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            db.add(ref)
            await db.commit()
            await db.refresh(ref)
            if on_candidate:
                await on_candidate({"kind": "created", "id": ref.id, "status": ref.status})
        return [ref.id]

    monkeypatch.setattr(reference_harvester, "harvest_by_keyword", fake_harvest)

    response = client.post(
        "/api/admin/references/harvest-keywords",
        json={
            "keywords": ["eco wood booth"],
            "max_per_keyword": 2,
            "style_hint": "eco_wood",
            "auto_approve": False,
        },
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    job = _wait_for_job(client, admin_headers, response.json()["job_id"])
    assert job["status"] == "completed"
    assert job["processed_count"] == 1
    assert job["pending_count"] == 1
    assert job["approved_count"] == 0
    assert job["failed_count"] == 0


def test_harvest_all_styles_uses_active_styles_and_max_per_style(
    client, admin_headers, monkeypatch
):
    calls: list[tuple[str, int, bool]] = []

    async def fake_harvest(
        keyword,
        count,
        *,
        auto_approve=True,
        auto_classify=False,
        style_hint=None,
        on_candidate=None,
    ):
        calls.append((keyword, count, auto_approve))
        async with AsyncSessionLocal() as db:
            slug = style_hint or "eco_wood"
            ref = CuratedReference(
                id=f"job-styles-{uuid.uuid4().hex[:8]}",
                image_url="/media/job/styles.png",
                thumbnail_url="/media/job/styles.png",
                category_slug=slug,
                style_tags=json.dumps([slug]),
                color_palette="[]",
                resolution="800x600",
                caption_text=keyword,
                status="approved" if auto_approve else "pending",
                used_for_training=False,
                category_slugs=json.dumps([slug]),
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            db.add(ref)
            await db.commit()
            await db.refresh(ref)
            if on_candidate:
                await on_candidate({"kind": "created", "id": ref.id, "status": ref.status})
        return [ref.id]

    monkeypatch.setattr(reference_harvester, "harvest_by_keyword", fake_harvest)

    response = client.post(
        "/api/admin/references/harvest-all-styles",
        json={"max_per_style": 4, "auto_approve": True},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    job = _wait_for_job(client, admin_headers, response.json()["job_id"])
    assert job["status"] == "completed"
    assert job["approved_count"] == 1
    assert job["processed_count"] == 1
    assert calls and calls[0][1] == 4
    assert calls[0][2] is True


def test_ingest_urls_stores_rows_with_auto_approve_false(
    client, admin_headers, monkeypatch
):
    async def _allow_booth(image_bytes: bytes | None) -> dict:
        return {
            "is_exhibition_booth": True,
            "booth_confidence": 0.95,
            "rejection_reason": None,
        }

    monkeypatch.setattr(
        "app.services.reference_classifier.check_booth_only", _allow_booth
    )

    async def fake_ingest(
        url,
        *,
        auto_approve=True,
        auto_classify=True,
        on_candidate=None,
    ):
        return await reference_harvester._store_reference(
            data=_png_bytes(),
            filename="url-test.png",
            source_url=url,
            caption=url,
            auto_approve=auto_approve,
            auto_classify=False,
            on_candidate=on_candidate,
        )

    monkeypatch.setattr(reference_harvester, "ingest_url", fake_ingest)

    response = client.post(
        "/api/admin/references/ingest-urls",
        json={"urls": ["https://example.com/booth.png"], "auto_approve": False},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    job = _wait_for_job(client, admin_headers, response.json()["job_id"])
    assert job["status"] == "completed"
    assert job["processed_count"] == 1
    assert job["pending_count"] == 1


def test_upload_honors_auto_approve_and_quality_threshold(
    client, admin_headers, monkeypatch
):
    async def _allow_booth(image_bytes: bytes | None) -> dict:
        return {
            "is_exhibition_booth": True,
            "booth_confidence": 0.95,
            "rejection_reason": None,
        }

    monkeypatch.setattr(
        "app.services.reference_classifier.check_booth_only", _allow_booth
    )

    quality = {"value": 9.0}

    async def fake_classify(ref_id, db):
        ref = await db.get(CuratedReference, ref_id)
        ref.quality_score = quality["value"]
        ref.lighting_profile = "studio"
        ref.prompt_blueprint = "blueprint upload"
        ref.category_slug = "eco_wood"
        ref.category_slugs = json.dumps(["eco_wood"])
        ref.primary_style_slug = "eco_wood"
        ref.status = "approved"
        await db.commit()
        await db.refresh(ref)
        return {"status": "approved"}

    monkeypatch.setattr("app.services.reference_classifier.classify_reference", fake_classify)

    # auto_approve=False wajib pending meski vision valid.
    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "false"},
        files={"file": ("upload-low.png", _png_bytes(variant=0), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"

    # auto_approve=True + kualitas tinggi -> approved.
    response_two = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("upload-high.png", _png_bytes((10, 10, 200), variant=1), "image/png")},
        headers=admin_headers,
    )
    assert response_two.status_code == 201, response_two.text
    assert response_two.json()["status"] == "approved"

    # Ambil kualitas 6/10: auto-approve tidak memublikasikan kualitas rendah.
    quality["value"] = 5.0
    response_three = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("upload-lowquality.png", _png_bytes((200, 10, 10), variant=2), "image/png")},
        headers=admin_headers,
    )
    assert response_three.status_code == 201, response_three.text
    assert response_three.json()["status"] == "pending"


def test_reclassify_updates_metadata_from_classifier(
    client, admin_headers, temp_reference, monkeypatch
):
    async def fake_classify(ref_id, db):
        ref = await db.get(CuratedReference, ref_id)
        ref.quality_score = 7.25
        ref.lighting_profile = "studio"
        ref.prompt_blueprint = "blueprint baru"
        ref.category_slug = "eco_wood"
        ref.category_slugs = json.dumps(["eco_wood"])
        ref.primary_style_slug = "eco_wood"
        ref.status = "rejected"  # bukan hardcode approved
        await db.commit()
        await db.refresh(ref)
        return {"status": "rejected"}

    monkeypatch.setattr("app.api.routes.admin.classify_reference", fake_classify)

    response = client.post(
        f"/api/admin/references/{temp_reference}/reclassify",
        json={},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["quality_score"] == 7.25
    assert body["lighting_profile"] == "studio"
    assert body["prompt_blueprint"] == "blueprint baru"
    assert body["category_slug"] == "eco_wood"


def test_job_failure_records_error_log(db_path):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    job_id = f"job-fail-{uuid.uuid4().hex[:8]}"
    with Session(engine) as session:
        session.add(ReferenceHarvestJob(id=job_id, type="keyword", status="queued"))
        session.commit()

    asyncio.run(run_reference_job(job_id, "unknown_kind", {}))

    with Session(engine) as session:
        job = session.get(ReferenceHarvestJob, job_id)
        assert job is not None
        assert job.status == "failed"
        assert job.error_log and "jenis job tidak dikenal" in job.error_log
    engine.dispose()