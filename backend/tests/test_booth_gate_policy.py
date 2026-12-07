"""Kebijakan gate booth pameran (booth-only) untuk seluruh ingesti referensi.

Cakupan:
  * Pengayaan query harvester: konteks booth saja, TANPA bias sudut kamera.
  * Gate `check_booth_only`: sudut apa pun lolos selama is_exhibition_booth;
    non-booth ditolak; gagal Vision fail-closed.
  * `_store_reference` menolak non-booth TANPA insert DB dan TANPA file orphan.
  * Upload multi-file: sukses parsial (1 diterima + 1 ditolak) dengan
    hasil per-file; ingest URL menolak non-booth.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import uuid
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CuratedReference
from app.services import reference_classifier, reference_harvester
from app.services.reference_classifier import (
    NON_BOOTH_LOG_PREFIX,
    NonBoothError,
    check_booth_only,
)
from app.storage import get_storage


def _png_bytes(color=(30, 120, 90), size=(800, 600), variant: int = 0) -> bytes:
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    if variant % 3 == 0:
        draw.rectangle([size[0] // 5, size[1] // 5, size[0] * 4 // 5, size[1] // 2], fill=(255, 255, 255))
    elif variant % 3 == 1:
        draw.ellipse([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4], fill=(255, 255, 255))
    else:
        draw.polygon(
            [(size[0] // 2, size[1] // 5), (size[0] * 4 // 5, size[1] * 4 // 5), (size[0] // 5, size[1] * 4 // 5)],
            fill=(255, 255, 255),
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _allow_booth():
    async def _gate(image_bytes: bytes | None) -> dict:
        return {
            "is_exhibition_booth": True,
            "booth_confidence": 0.95,
            "rejection_reason": None,
        }

    return _gate


def _reject_gate(reason: str = "Ditolak: gambar bukan booth pameran"):
    async def _gate(image_bytes: bytes | None) -> dict:
        return {
            "is_exhibition_booth": False,
            "booth_confidence": 0.1,
            "rejection_reason": reason,
        }

    return _gate


def _reference_count(db_path) -> int:
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        with Session(engine) as session:
            return len(session.scalars(select(CuratedReference.id)).all())
    finally:
        engine.dispose()


# --------------------------------------------------------------------------- #
# Pengayaan query                                                             #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "keyword",
    [
        "minimalist booth",
        "eco wood booth front view",
        "industrial booth side view",
        "luxury booth three-quarter",
    ],
)
def test_enrich_search_query_has_booth_context_without_angle_bias(keyword):
    from app.services.booth_policy import has_booth_context

    enriched = reference_harvester.enrich_search_query(keyword)
    assert "front view straight on elevation" not in enriched
    assert has_booth_context(enriched)
    # Idempoten: pengayaan ganda tidak menggandakan konteks.
    assert reference_harvester.enrich_search_query(enriched) == enriched


def test_enrich_search_query_appends_booth_when_missing():
    enriched = reference_harvester.enrich_search_query("industrial raw")
    assert enriched.count("exhibition booth") == 1


# --------------------------------------------------------------------------- #
# Gate: matriks booth (tanpa jaringan; gateway dimock)                        #
# --------------------------------------------------------------------------- #


def _mock_gateway(monkeypatch, raw: str | None):
    async def _fake_post(**kwargs):
        return raw

    monkeypatch.setattr(reference_classifier, "post_chat_completion", _fake_post)
    monkeypatch.setattr(
        reference_classifier, "resolve_vision_config", lambda: ("http://gateway", None, "m", 5.0)
    )


@pytest.mark.parametrize("is_booth", [True, False])
def test_check_booth_only_matrix(monkeypatch, is_booth):
    raw = json.dumps(
        {
            # Field sudut (bila dikirim model lama) wajib diabaikan total.
            "camera_angle": "side_view",
            "is_front_view": False,
            "is_exhibition_booth": is_booth,
            "booth_confidence": 0.88,
            "rejection_reason": None if is_booth else "rumah",
        }
    )
    _mock_gateway(monkeypatch, raw)
    result = asyncio.run(check_booth_only(_png_bytes()))
    assert result["is_exhibition_booth"] is is_booth
    assert result["gateway_unavailable"] is False  # vonis model eksplisit
    assert "camera_angle" not in result
    assert "is_front_view" not in result
    if is_booth:
        assert result["rejection_reason"] is None
    else:
        assert result["rejection_reason"] and "bukan booth pameran" in result["rejection_reason"]
        assert 0.0 <= result["booth_confidence"] <= 1.0


def test_check_booth_only_fail_closed_on_gateway_failure(monkeypatch):
    _mock_gateway(monkeypatch, None)
    result = asyncio.run(check_booth_only(_png_bytes()))
    assert result["is_exhibition_booth"] is False
    assert result["gateway_unavailable"] is True
    assert result["rejection_reason"]


def test_check_booth_only_fail_closed_on_invalid_json(monkeypatch):
    _mock_gateway(monkeypatch, "bukan json sama sekali")
    result = asyncio.run(check_booth_only(_png_bytes()))
    assert result["is_exhibition_booth"] is False
    assert result["gateway_unavailable"] is True


def test_check_booth_only_fail_closed_without_bytes(monkeypatch):
    _mock_gateway(monkeypatch, json.dumps({"is_exhibition_booth": True}))
    result = asyncio.run(check_booth_only(None))
    assert result["is_exhibition_booth"] is False
    assert result["gateway_unavailable"] is True


# --------------------------------------------------------------------------- #
# Penolakan: tanpa insert DB, tanpa file orphan                               #
# --------------------------------------------------------------------------- #


def test_store_reference_rejects_non_booth_without_db_or_files(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_booth_only", _reject_gate())
    before = _reference_count(db_path)
    storage_root = Path(settings.storage_local_root).resolve()
    with pytest.raises(NonBoothError):
        asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes(variant=2),
                filename="rejected-house.png",
                source_url=None,
                caption="rejected",
                auto_approve=True,
                auto_classify=False,
            )
        )
    assert _reference_count(db_path) == before
    # Tidak ada berkas WebP baru yang tertinggal dari bytes yang ditolak.
    import hashlib

    digest = hashlib.sha256(_png_bytes(variant=2)).hexdigest()
    assert not (storage_root / "references" / "full" / f"{digest}.webp").exists()
    assert not (storage_root / "references" / "thumbs" / f"{digest}.webp").exists()


def test_store_reference_accepts_booth_any_angle(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_booth_only", _allow_booth())
    storage = get_storage()
    suffix = uuid.uuid4().hex[:8]
    try:
        result = asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes((200, 40, 40), variant=1),
                filename=f"accepted-{suffix}.png",
                source_url=None,
                caption=f"booth-accept-{suffix}",
                auto_approve=True,
                auto_classify=False,
            )
        )
        assert result["kind"] == "created"
        url = asyncio.run(storage.save(f"references/full/booth-probe-{suffix}.webp", b"probe", "image/webp"))
        assert url.endswith(f"booth-probe-{suffix}.webp")
    finally:
        # Jangan cemari DB sesi-bersama untuk test file berikutnya.
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        try:
            with Session(engine) as session:
                for row in session.scalars(
                    select(CuratedReference).where(CuratedReference.caption_text == f"booth-accept-{suffix}")
                ).all():
                    session.delete(row)
                session.commit()
        finally:
            engine.dispose()


# --------------------------------------------------------------------------- #
# Upload multi-file: sukses parsial + hasil per-file                           #
# --------------------------------------------------------------------------- #


def test_upload_multi_file_partial_success(client, admin_headers, monkeypatch, db_path):
    calls = {"count": 0}

    async def _selective_gate(image_bytes: bytes | None) -> dict:
        calls["count"] += 1
        # File pertama lolos, sisanya ditolak booth.
        if calls["count"] == 1:
            return {
                "is_exhibition_booth": True,
                "booth_confidence": 0.93,
                "rejection_reason": None,
            }
        return {
            "is_exhibition_booth": False,
            "booth_confidence": 0.1,
            "rejection_reason": "Ditolak: gambar bukan booth pameran",
        }

    monkeypatch.setattr(reference_classifier, "check_booth_only", _selective_gate)

    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files=[
            ("files", ("booth-ok.png", _png_bytes((10, 200, 60), variant=0), "image/png")),
            ("files", ("house-no.png", _png_bytes((60, 10, 200), variant=1), "image/png")),
        ],
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created_id = body.get("id")
    try:
        assert body["status"] in {"approved", "pending"}
        results = {item["filename"]: item for item in body["upload_results"]}
        assert results["booth-ok.png"]["status"] in {"created", "duplicate"}
        assert results["house-no.png"]["status"] == "rejected_non_booth"
        assert "bukan booth pameran" in results["house-no.png"]["reason"]
    finally:
        if created_id:
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            try:
                with Session(engine) as session:
                    row = session.get(CuratedReference, created_id)
                    if row is not None:
                        session.delete(row)
                        session.commit()
            finally:
                engine.dispose()


def test_upload_all_non_booth_returns_422_with_reason(client, admin_headers, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_booth_only", _reject_gate())
    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("facade.png", _png_bytes((200, 200, 10), variant=2), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 422, response.text
    assert "bukan booth pameran" in response.text


def test_upload_gateway_outage_returns_201_pending_unverified(client, admin_headers, monkeypatch, db_path):
    """Rute upload saat gateway mati + flag MATI: 201 + status pending_unverified + warning."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", False)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())
    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("booth-unverified.png", _png_bytes((120, 40, 200), variant=0), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created_id = body.get("id")
    try:
        assert body["status"] == "pending"
        results = {item["filename"]: item for item in body["upload_results"]}
        item = results["booth-unverified.png"]
        assert item["status"] == "pending_unverified"
        assert "tidak terjangkau" in item["reason"]
    finally:
        if created_id:
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            try:
                with Session(engine) as session:
                    row = session.get(CuratedReference, created_id)
                    if row is not None:
                        session.delete(row)
                        session.commit()
            finally:
                engine.dispose()


# --------------------------------------------------------------------------- #
# Ingest URL: penolakan tercatat sebagai rejected_non_booth                   #
# --------------------------------------------------------------------------- #


def test_ingest_url_rejected_non_booth_records_marker(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_booth_only", _reject_gate())
    before = _reference_count(db_path)
    seen: list[dict] = []

    async def _callback(result: dict) -> None:
        seen.append(result)

    # Unduh dimock; gate menolak sebelum insert.
    import app.services.reference_harvester as harvester

    async def _safe_true(url: str) -> bool:
        return True

    class _FakeResp:
        content = _png_bytes((15, 15, 15), variant=0)

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(harvester.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(harvester, "is_safe_url", _safe_true)

    result = asyncio.run(
        reference_harvester.ingest_url(
            "https://example.com/house.png",
            auto_approve=True,
            auto_classify=False,
            on_candidate=_callback,
        )
    )
    assert result["kind"] == "rejected_non_booth"
    assert NON_BOOTH_LOG_PREFIX in result["error"]
    assert seen and seen[0]["kind"] == "rejected_non_booth"
    assert _reference_count(db_path) == before


def test_harvest_keywords_scans_past_rejections_via_callback(db_path, monkeypatch):
    """Overscan: kandidat ditolak tidak menghentikan pencocokan target."""
    seen_queries: list[str] = []

    def _fake_search(keyword: str, count: int) -> list[dict]:
        seen_queries.append(keyword)
        base = "https://example.com/img"
        return [{"image": f"{base}-{i}.png"} for i in range(count)]

    monkeypatch.setattr(reference_harvester, "_search_images", _fake_search)
    calls = {"n": 0}

    async def _first_reject_then_accept(image_bytes: bytes | None) -> dict:
        calls["n"] += 1
        if calls["n"] <= 1:
            return {
                "is_exhibition_booth": False,
                "booth_confidence": 0.1,
                "rejection_reason": "Ditolak: gambar bukan booth pameran",
            }
        return {
            "is_exhibition_booth": True,
            "booth_confidence": 0.9,
            "rejection_reason": None,
        }

    monkeypatch.setattr(reference_classifier, "check_booth_only", _first_reject_then_accept)

    class _FakeResp:
        def __init__(self, content: bytes):
            self.content = content

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            # Bytes berbeda per hasil agar dHash tidak saling duplikat.
            return _FakeResp(_png_bytes((calls["n"], calls["n"] % 90, 70), variant=calls["n"] % 3))

    monkeypatch.setattr(reference_harvester.httpx, "AsyncClient", _FakeClient)

    events: list[dict] = []

    async def _callback(result: dict) -> None:
        events.append(result)

    created = asyncio.run(
        reference_harvester.harvest_by_keyword(
            "minimalist booth",
            1,
            auto_approve=True,
            auto_classify=False,
            on_candidate=_callback,
        )
    )
    try:
        from app.services.booth_policy import has_booth_context

        assert seen_queries and "front view" not in seen_queries[0]
        assert has_booth_context(seen_queries[0])
        assert len(created) == 1
        kinds = [event.get("kind") for event in events]
        assert kinds.count("rejected_non_booth") == 1
        assert kinds.count("created") == 1
    finally:
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        try:
            with Session(engine) as session:
                for ref_id in created:
                    row = session.get(CuratedReference, ref_id)
                    if row is not None:
                        session.delete(row)
                session.commit()
        finally:
            engine.dispose()


# --------------------------------------------------------------------------- #
# Prompt: aturan TERIMA booth kosong/basic/render + blokir non-booth sejati    #
# --------------------------------------------------------------------------- #


def test_booth_prompt_accepts_empty_basic_and_renders():
    """Kedua prompt memuat aturan TERIMA eksplisit (kosong/basic/render 3D)."""
    from app.services.reference_classifier import _build_booth_prompt, _build_prompt

    gate_prompt = _build_booth_prompt()
    for marker in (
        "KOSONG/tanpa furnitur",
        "BASIC/minimalis/shell-scheme",
        "render arsitektur 3D",
        "latar putih/abu-abu/netral",
        "tanpa meja, kursi, counter",
    ):
        assert marker in gate_prompt
    classifier_prompt = _build_prompt([])
    for marker in ("KOSONG/tanpa furnitur", "shell-scheme", "render arsitektur 3D"):
        assert marker in classifier_prompt


def test_booth_prompt_still_blocks_true_non_booths():
    """Aturan tolak keras tetap utuh: rumah/fasad/interior permanen/kafe."""
    from app.services.reference_classifier import _build_booth_prompt

    prompt = _build_booth_prompt()
    for marker in (
        "rumah tinggal",
        "fasad gedung permanen",
        "interior ruangan permanen",
        "restoran",
        "phone/diner/toll",
    ):
        assert marker in prompt


# --------------------------------------------------------------------------- #
# Vision gateway: tepat 1x retry transien, tanpa retry 4xx                    #
# --------------------------------------------------------------------------- #


def _run_gateway(script, monkeypatch, *, reset=True, posts=None, sleeps=None):
    """Jalankan post_chat_completion dengan HTTP terskrip; kembalikan (hasil, posts, sleeps)."""
    import httpx as httpx_mod

    import app.services.vision_gateway as gateway

    if posts is None:
        posts = []
    if sleeps is None:
        sleeps = []

    class _FakeResp:
        def __init__(self, status: int, payload):
            self.status_code = status
            self._payload = payload
            self.text = payload if isinstance(payload, str) else json.dumps(payload)
            self.headers = {"content-type": "application/json"}
            self.content = self.text.encode()

        def json(self):
            if isinstance(self._payload, str):
                raise ValueError("bukan JSON")
            return self._payload

    script_iter = iter(script)

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, headers=None, json=None):
            posts.append(json or {})
            action = next(script_iter)
            if action[0] == "raise":
                raise action[1]
            return _FakeResp(action[1], action[2])

    async def _no_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(gateway.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(gateway.asyncio, "sleep", _no_sleep)
    if reset:
        gateway.reset_vision_circuit()
    result = asyncio.run(
        gateway.post_chat_completion(
            api_url="http://gateway/v1",
            api_key=None,
            model="m",
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=10,
            timeout=1.0,
        )
    )
    return result, posts, sleeps


def _ok_choices(text: str = "OK") -> dict:
    return {"choices": [{"message": {"content": text}}]}


def test_gateway_retries_once_on_503_then_succeeds(monkeypatch):
    result, posts, sleeps = _run_gateway(
        [("status", 503, "overload"), ("status", 200, _ok_choices())], monkeypatch
    )
    assert result == "OK"
    assert len(posts) == 2
    assert sleeps == [1.0]


def test_gateway_retries_once_on_read_timeout_then_succeeds(monkeypatch):
    import httpx as httpx_mod

    result, posts, sleeps = _run_gateway(
        [
            ("raise", httpx_mod.ReadTimeout("tutup", request=None)),
            ("status", 200, _ok_choices()),
        ],
        monkeypatch,
    )
    assert result == "OK"
    assert len(posts) == 2
    assert sleeps == [1.0]


def test_gateway_no_retry_on_400_or_401(monkeypatch):
    for status in (400, 401):
        result, posts, sleeps = _run_gateway([("status", status, "tidak sah")], monkeypatch)
        assert result is None
        assert len(posts) == 1
        assert sleeps == []


def test_gateway_gives_up_after_second_503(monkeypatch):
    result, posts, sleeps = _run_gateway(
        [("status", 503, "a"), ("status", 503, "b")], monkeypatch
    )
    assert result is None
    assert len(posts) == 2
    assert sleeps == [1.0]


def test_gateway_retries_once_on_400_unavailable_then_succeeds(monkeypatch):
    result, posts, sleeps = _run_gateway(
        [
            ("status", 400, '{"error": "Upstream request failed: Model is unavailable."}'),
            ("status", 200, _ok_choices()),
        ],
        monkeypatch,
    )
    assert result == "OK"
    assert len(posts) == 2
    assert sleeps == [1.0]


def test_gateway_no_retry_on_400_without_unavailable(monkeypatch):
    result, posts, sleeps = _run_gateway(
        [("status", 400, '{"error": "bad request: unknown field"}')], monkeypatch
    )
    assert result is None
    assert len(posts) == 1
    assert sleeps == []


def test_gateway_gives_up_after_second_unavailable_400(monkeypatch):
    result, posts, sleeps = _run_gateway(
        [
            ("status", 400, "Model is unavailable"),
            ("status", 400, "MODEL IS UNAVAILABLE"),
        ],
        monkeypatch,
    )
    assert result is None
    assert len(posts) == 2
    assert sleeps == [1.0]


def test_classify_none_response_logs_gateway_warning_not_json_warning(monkeypatch):
    """raw=None (gateway gagal) -> warning gateway; status baris tak tersentuh."""
    from app.db.session import AsyncSessionLocal

    async def _gateway_none(**kwargs):
        return None

    monkeypatch.setattr(reference_classifier, "post_chat_completion", _gateway_none)

    records: list[logging.LogRecord] = []

    class _Sink(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    target = logging.getLogger("booth.reference_classifier")
    sink = _Sink(level=logging.WARNING)
    target.addHandler(sink)
    try:
        async def _scenario():
            async with AsyncSessionLocal() as db:
                ref = CuratedReference(
                    image_url="/media/references/nope-none.png",
                    category_slug="eco_wood",
                    status="pending",
                    caption_text="gateway-none-warning",
                    style_tags="[]",
                    color_palette="[]",
                    category_slugs='["eco_wood"]',
                    used_for_training=False,
                )
                db.add(ref)
                await db.commit()
                await db.refresh(ref)
                try:
                    result = await reference_classifier.classify_reference(ref.id, db)
                    assert result is None
                    assert ref.status == "pending"
                finally:
                    await db.delete(ref)
                    await db.commit()

        asyncio.run(_scenario())
    finally:
        target.removeHandler(sink)
    messages = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert any("tidak merespons" in m for m in messages)
    assert not any("tidak valid JSON" in m for m in messages)


def test_vision_timeout_default_is_20s():
    from app.core.config import Settings

    assert Settings.model_fields["vision_timeout_seconds"].default == 20.0


def test_vision_model_defaults_resolve_to_open1():
    """Semua default model Vision menunjuk combo 9Router open1."""
    from app.core.config import Settings
    from app.services.vision_gateway import DEFAULT_GATEWAY_MODEL

    fields = Settings.model_fields
    assert fields["asset_classify_model"].default == "open1"
    assert fields["vision_gateway_model"].default == "open1"
    assert fields["default_vision_gateway_model"].default == "open1"
    assert DEFAULT_GATEWAY_MODEL == "open1"


# --------------------------------------------------------------------------- #
# Toleransi gangguan: upload pending, harvest/URL failed (bukan non-booth)     #
# --------------------------------------------------------------------------- #


def _unavailable_gate():
    async def _gate(image_bytes: bytes | None) -> dict:
        return {
            "is_exhibition_booth": False,
            "booth_confidence": 0.0,
            "gateway_unavailable": True,
            "rejection_reason": "Layanan verifikasi Vision sedang tidak terjangkau.",
        }

    return _gate


def test_upload_gateway_outage_persists_pending_unverified(db_path, monkeypatch):
    """Upload saat gateway mati + flag MATI: disimpan pending + warning, BUKAN ditolak."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", False)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())
    suffix = uuid.uuid4().hex[:8]
    result = asyncio.run(
        reference_harvester.store_uploaded_image(
            _png_bytes((10, 200, 120), variant=1),
            f"outage-{suffix}.png",
            auto_approve=True,
            auto_classify=True,  # dilewati otomatis saat gateway mati
        )
    )
    assert result["kind"] == "pending_unverified"
    assert result["status"] == "pending"
    assert "tidak terjangkau" in result["warning"]
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        with Session(engine) as session:
            row = session.scalars(
                select(CuratedReference).where(CuratedReference.id == result["id"])
            ).one()
            assert row.status == "pending"
            image_url, thumb_url = row.image_url, row.thumbnail_url
            session.delete(row)
            session.commit()
    finally:
        engine.dispose()
    storage_root = Path(settings.storage_local_root).resolve()
    for url in (image_url, thumb_url):
        target = storage_root / url[len("/media/") :]
        assert target.is_file()
        target.unlink()


def test_harvest_gateway_outage_records_failed_not_non_booth(monkeypatch):
    """Harvest saat gateway mati + flag MATI: kind failed + marker outage, counter non-booth bersih."""
    from app.services.reference_classifier import GATEWAY_UNAVAILABLE_LOG_PREFIX

    monkeypatch.setattr(settings, "vision_fail_open_on_outage", False)
    monkeypatch.setattr(
        reference_harvester,
        "_search_images",
        lambda keyword, count: [{"image": "https://example.com/booth.jpg", "title": "nice expo booth"}],
    )
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())

    class _FakeResp:
        def __init__(self, content: bytes):
            self.content = content

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            return _FakeResp(_png_bytes((60, 60, 200), variant=0))

    monkeypatch.setattr(reference_harvester.httpx, "AsyncClient", _FakeClient)
    events: list[dict] = []

    async def _callback(result: dict) -> None:
        events.append(result)

    created = asyncio.run(
        reference_harvester.harvest_by_keyword(
            "expo booth",
            1,
            auto_approve=True,
            auto_classify=False,
            on_candidate=_callback,
        )
    )
    assert created == []
    assert len(events) == 1
    assert events[0]["kind"] == "failed"
    assert GATEWAY_UNAVAILABLE_LOG_PREFIX in events[0]["error"]
    assert NON_BOOTH_LOG_PREFIX not in events[0]["error"]


def test_ingest_url_gateway_outage_returns_failed_with_marker(monkeypatch):
    """Ingest URL saat gateway mati + flag MATI: kind failed + marker outage."""
    import app.services.reference_harvester as harvester
    from app.services.reference_classifier import GATEWAY_UNAVAILABLE_LOG_PREFIX

    monkeypatch.setattr(settings, "vision_fail_open_on_outage", False)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())

    async def _safe_true(url: str) -> bool:
        return True

    class _FakeResp:
        content = _png_bytes((200, 200, 40), variant=2)

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(harvester.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(harvester, "is_safe_url", _safe_true)
    result = asyncio.run(
        reference_harvester.ingest_url(
            "https://example.com/booth.png",
            auto_approve=True,
            auto_classify=False,
        )
    )
    assert result["kind"] == "failed"
    assert GATEWAY_UNAVAILABLE_LOG_PREFIX in result["error"]
    assert NON_BOOTH_LOG_PREFIX not in result["error"]


# --------------------------------------------------------------------------- #
# Fail-open: admisi saat gateway mati (flag default True)                      #
# --------------------------------------------------------------------------- #


def _delete_reference_row(db_path, ref_id):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        with Session(engine) as session:
            row = session.get(CuratedReference, ref_id)
            if row is not None:
                session.delete(row)
                session.commit()
    finally:
        engine.dispose()


def test_fail_open_healthy_true_stays_verified_without_marker(db_path, monkeypatch):
    """Vonis true + flag True: created approved TANPA tag vision_bypassed."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _allow_booth())
    result = asyncio.run(
        reference_harvester._store_reference(
            data=_png_bytes((30, 200, 90), variant=0),
            filename="healthy-true.png",
            source_url=None,
            caption="healthy-true",
            auto_approve=True,
            auto_classify=False,
        )
    )
    try:
        assert result["kind"] == "created"
        assert result["status"] == "approved"
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        try:
            with Session(engine) as session:
                row = session.get(CuratedReference, result["id"])
                assert "vision_bypassed" not in (row.style_tags or "")
        finally:
            engine.dispose()
    finally:
        _delete_reference_row(db_path, result["id"])


def test_fail_open_explicit_false_still_rejects(db_path, monkeypatch):
    """Vonis model false + flag True: TETAP NonBoothError, tanpa insert."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _reject_gate())
    before = _reference_count(db_path)
    with pytest.raises(NonBoothError):
        asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes((200, 60, 60), variant=2),
                filename="explicit-false.png",
                source_url=None,
                caption="explicit-false",
                auto_approve=True,
                auto_classify=False,
            )
        )
    assert _reference_count(db_path) == before


def test_fail_open_upload_outage_approves_with_marker(db_path, monkeypatch):
    """Upload + gateway mati + flag True: fail_open_approved + tag audit."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())
    suffix = uuid.uuid4().hex[:8]
    result = asyncio.run(
        reference_harvester.store_uploaded_image(
            _png_bytes((90, 30, 200), variant=1),
            f"failopen-{suffix}.png",
            auto_approve=True,
            auto_classify=True,
        )
    )
    assert result["kind"] == "fail_open_approved"
    assert result["status"] == "approved"
    assert "tanpa verifikasi Vision" in result["warning"]
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        with Session(engine) as session:
            row = session.scalars(
                select(CuratedReference).where(CuratedReference.id == result["id"])
            ).one()
            assert row.status == "approved"
            assert "vision_bypassed" in (row.style_tags or "")
            image_url, thumb_url = row.image_url, row.thumbnail_url
            session.delete(row)
            session.commit()
    finally:
        engine.dispose()
    storage_root = Path(settings.storage_local_root).resolve()
    for url in (image_url, thumb_url):
        target = storage_root / url[len("/media/") :]
        assert target.is_file()
        target.unlink()


def test_fail_open_upload_respects_auto_approve_false(db_path, monkeypatch):
    """Fail-open + auto_approve=False eksplisit: disimpan pending (tak ditolak)."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())
    suffix = uuid.uuid4().hex[:8]
    result = asyncio.run(
        reference_harvester.store_uploaded_image(
            _png_bytes((200, 150, 30), variant=0),
            f"failopen-pending-{suffix}.png",
            auto_approve=False,
            auto_classify=True,
        )
    )
    try:
        assert result["kind"] == "fail_open_approved"
        assert result["status"] == "pending"
    finally:
        _delete_reference_row(db_path, result["id"])


def test_fail_open_harvest_outage_approves_and_counts(db_path, monkeypatch):
    """Harvest + gateway mati + flag True: created fail-open, marker info, target tercapai."""
    from app.services.reference_classifier import FAIL_OPEN_LOG_PREFIX

    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(
        reference_harvester,
        "_search_images",
        lambda keyword, count: [{"image": "https://example.com/booth.jpg", "title": "nice expo booth"}],
    )
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())

    class _FakeResp:
        def __init__(self, content: bytes):
            self.content = content

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            return _FakeResp(_png_bytes((40, 180, 120), variant=1))

    monkeypatch.setattr(reference_harvester.httpx, "AsyncClient", _FakeClient)
    events: list[dict] = []

    async def _callback(result: dict) -> None:
        events.append(result)

    created = asyncio.run(
        reference_harvester.harvest_by_keyword(
            "expo booth",
            1,
            auto_approve=True,
            auto_classify=False,
            on_candidate=_callback,
        )
    )
    try:
        assert len(created) == 1
        assert len(events) == 1
        assert events[0]["kind"] == "fail_open_approved"
        assert FAIL_OPEN_LOG_PREFIX in events[0]["error"]
        assert NON_BOOTH_LOG_PREFIX not in events[0]["error"]
    finally:
        for ref_id in created:
            _delete_reference_row(db_path, ref_id)


def test_fail_open_ingest_url_outage_approves(db_path, monkeypatch):
    """Ingest URL + gateway mati + flag True: fail_open_approved."""
    import app.services.reference_harvester as harvester
    from app.services.reference_classifier import FAIL_OPEN_LOG_PREFIX

    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())

    async def _safe_true(url: str) -> bool:
        return True

    class _FakeResp:
        content = _png_bytes((120, 200, 60), variant=2)

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(harvester.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(harvester, "is_safe_url", _safe_true)
    result = asyncio.run(
        reference_harvester.ingest_url(
            "https://example.com/booth-failopen.png",
            auto_approve=True,
            auto_classify=False,
        )
    )
    try:
        assert result["kind"] == "fail_open_approved"
        assert FAIL_OPEN_LOG_PREFIX in result["error"]
    finally:
        if result.get("id"):
            _delete_reference_row(db_path, result["id"])


def test_fail_open_local_media_still_rejects(db_path, monkeypatch):
    """Fail-open TIDAK melewati validasi media lokal (aspek/bytes)."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())
    before = _reference_count(db_path)
    with pytest.raises(ValueError, match="Aspect ratio unsupported"):
        asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes((80, 80, 80), size=(640, 1400)),
                filename="strip.png",
                source_url=None,
                caption="strip",
                auto_approve=True,
                auto_classify=False,
            )
        )
    with pytest.raises(ValueError, match="Invalid image file"):
        asyncio.run(
            reference_harvester._store_reference(
                data=b"bukan gambar",
                filename="rusak.png",
                source_url=None,
                caption="rusak",
                auto_approve=True,
                auto_classify=False,
            )
        )
    assert _reference_count(db_path) == before


def test_upload_fail_open_returns_201_approved(client, admin_headers, monkeypatch, db_path):
    """Rute upload + gateway mati + flag True: 201 fail_open_approved."""
    monkeypatch.setattr(settings, "vision_fail_open_on_outage", True)
    monkeypatch.setattr(reference_classifier, "check_booth_only", _unavailable_gate())
    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("booth-failopen.png", _png_bytes((140, 60, 220), variant=1), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created_id = body.get("id")
    try:
        assert body["status"] == "approved"
        results = {item["filename"]: item for item in body["upload_results"]}
        item = results["booth-failopen.png"]
        assert item["status"] == "fail_open_approved"
        assert "tanpa verifikasi Vision" in item["reason"]
    finally:
        if created_id:
            _delete_reference_row(db_path, created_id)


# --------------------------------------------------------------------------- #
# Circuit breaker: trip cepat, skip <1ms, pulih half-open                     #
# --------------------------------------------------------------------------- #


def test_circuit_opens_after_threshold_then_skips_http(monkeypatch):
    """2 gagal transien beruntun -> open; panggilan ke-3 tanpa HTTP sama sekali."""
    import app.services.vision_gateway as gateway

    monkeypatch.setattr(settings, "vision_circuit_breaker_threshold", 2)
    posts: list[dict] = []
    gateway.reset_vision_circuit()
    for _ in range(2):
        result, _, _ = _run_gateway(
            [("status", 503, "a"), ("status", 503, "b")],
            monkeypatch,
            reset=False,
            posts=posts,
        )
        assert result is None
    assert gateway.vision_circuit_snapshot()["state"] == "open"
    before = len(posts)
    result, _, _ = _run_gateway([("status", 200, _ok_choices())], monkeypatch, reset=False, posts=posts)
    assert result is None
    assert len(posts) == before  # dilewati: nol HTTP


def test_circuit_immediate_trip_on_402_and_429(monkeypatch):
    """402/429: 1 kegagalan langsung open, tanpa retry."""
    import app.services.vision_gateway as gateway

    for status in (402, 429):
        result, posts, sleeps = _run_gateway([( "status", status, "habis")], monkeypatch)
        assert result is None
        assert len(posts) == 1
        assert sleeps == []
        assert gateway.vision_circuit_snapshot()["state"] == "open"


def test_circuit_immediate_trip_on_quota_words(monkeypatch):
    """Body kuota/kredit/rate-limit: trip seketika tanpa retry."""
    import app.services.vision_gateway as gateway

    result, posts, _ = _run_gateway(
        [("status", 400, '{"error": "insufficient quota for model"}')], monkeypatch
    )
    assert result is None
    assert len(posts) == 1
    assert gateway.vision_circuit_snapshot()["state"] == "open"


def test_quota_keywords_exclude_max_tokens():
    """'max_tokens exceeded' (request kepanjangan) BUKAN sinyal kuota habis."""
    import app.services.vision_gateway as gateway

    assert gateway._body_signals_quota_exhaustion("Rate limit exceeded, retry later") is True
    assert gateway._body_signals_quota_exhaustion("Insufficient balance") is True
    assert gateway._body_signals_quota_exhaustion("invalid token") is True
    assert gateway._body_signals_quota_exhaustion("max_tokens exceeded") is False
    assert gateway._body_signals_quota_exhaustion("bad request") is False
    assert gateway._body_signals_quota_exhaustion(None) is False


def test_circuit_half_open_recovers_on_success(monkeypatch):
    """Cooldown berlalu -> probe half-open sukses -> closed, verifikasi normal lanjut."""
    import app.services.vision_gateway as gateway

    monkeypatch.setattr(settings, "vision_circuit_breaker_threshold", 1)
    monkeypatch.setattr(settings, "vision_circuit_breaker_seconds", 3600)
    result, posts, _ = _run_gateway([("status", 429, "habis")], monkeypatch)
    assert result is None
    assert gateway.vision_circuit_snapshot()["state"] == "open"
    gateway._CIRCUIT._opened_at -= 4000  # simulasikan cooldown berlalu
    result, posts, _ = _run_gateway(
        [("status", 200, _ok_choices())], monkeypatch, reset=False, posts=posts
    )
    assert result == "OK"
    assert gateway.vision_circuit_snapshot() == {"state": "closed", "failures": 0}


def test_circuit_half_open_failure_extends_cooldown(monkeypatch):
    """Probe half-open gagal -> tetap open dengan cooldown baru."""
    import app.services.vision_gateway as gateway

    monkeypatch.setattr(settings, "vision_circuit_breaker_threshold", 1)
    monkeypatch.setattr(settings, "vision_circuit_breaker_seconds", 3600)
    _run_gateway([("status", 429, "habis")], monkeypatch)
    assert gateway.vision_circuit_snapshot()["state"] == "open"
    first_opened = gateway._CIRCUIT._opened_at
    gateway._CIRCUIT._opened_at -= 4000
    result, _, _ = _run_gateway(
        [("status", 503, "a"), ("status", 503, "b")], monkeypatch, reset=False
    )
    assert result is None
    snap = gateway.vision_circuit_snapshot()
    assert snap["state"] == "open"
    assert gateway._CIRCUIT._opened_at > first_opened - 4000
