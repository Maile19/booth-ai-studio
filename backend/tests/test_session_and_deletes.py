"""Regresi session JWT, DELETE project, dan DELETE referensi admin."""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    AUTH_COOKIE_NAME,
    create_access_token,
    decode_access_token,
)
from app.db.models import (
    CanvasPlacement,
    CuratedReference,
    Project,
    RenderJob,
    User,
    UserAsset,
)
from app.main import app
from app.storage import get_storage


def _sync_session(db_path):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    return engine, Session(engine)


def _user_id(session, email: str) -> str:
    return session.scalar(select(User.id).where(User.email == email))


def test_login_sets_signed_persistent_cookie():
    with TestClient(app) as fresh:
        res = fresh.post(
            "/api/auth/login",
            data={"username": "user@booth.ai", "password": "demo-password"},
        )
    assert res.status_code == 200
    body = res.json()
    payload = decode_access_token(body["access_token"])
    assert payload is not None
    assert payload["sub"] == "user@booth.ai"
    assert payload["exp"] - payload["iat"] == 30 * 24 * 3600
    assert body["expires_in"] == 30 * 24 * 3600

    cookie = res.headers["set-cookie"]
    assert f"{AUTH_COOKIE_NAME}=" in cookie
    assert "Max-Age=2592000" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Secure" not in cookie


def test_auth_accepts_bearer_and_cookie_rejects_legacy_and_invalid():
    token = create_access_token("user@booth.ai", "user")
    with TestClient(app) as fresh:
        assert fresh.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        assert fresh.get("/api/auth/me", headers={"Authorization": "Bearer user@booth.ai"}).status_code == 401
        expired = create_access_token("user@booth.ai", "user", ttl_seconds=-10)
        assert fresh.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
        assert fresh.get("/api/auth/me", headers={"Authorization": "Bearer bad.token.value"}).status_code == 401

        res = fresh.post(
            "/api/auth/login",
            data={"username": "user@booth.ai", "password": "demo-password"},
        )
        assert res.status_code == 200
        assert fresh.get("/api/auth/me").status_code == 200


def test_logout_clears_cookie_and_sync_cookie_restores_evicted_session():
    with TestClient(app) as fresh:
        res = fresh.post(
            "/api/auth/login",
            data={"username": "user@booth.ai", "password": "demo-password"},
        )
        token = res.json()["access_token"]

        out = fresh.post("/api/auth/logout")
        assert out.status_code == 200
        assert "Max-Age=0" in out.headers["set-cookie"]
        assert fresh.get("/api/auth/me").status_code == 401

        bad = fresh.post("/api/auth/sync-cookie", headers={"Authorization": "Bearer nope"})
        assert bad.status_code == 401

        sync = fresh.post("/api/auth/sync-cookie", headers={"Authorization": f"Bearer {token}"})
        assert sync.status_code == 200
        assert "Max-Age=2592000" in sync.headers["set-cookie"]
        assert fresh.get("/api/auth/me").status_code == 200


def test_delete_project_cascades_render_jobs_but_keeps_shared_assets(client, auth_headers, db_path):
    storage = get_storage()
    engine, session = _sync_session(db_path)
    try:
        user_id = _user_id(session, "user@booth.ai")
        suffix = uuid.uuid4().hex[:10]
        project_id = f"proj-del-{suffix}"
        asset_id = f"asset-del-{suffix}"
        placement_id = f"place-del-{suffix}"
        job_id = f"job-del-{suffix}"

        keys = {
            "composite": f"renders/{suffix}-composite.png",
            "mask": f"renders/{suffix}-mask.png",
            "output": f"renders/{suffix}-output.png",
            "missing": f"renders/{suffix}-missing.png",
        }
        for key in keys.values():
            asyncio.run(storage.save(key, b"png", "image/png"))

        session.add(UserAsset(
            id=asset_id,
            user_id=user_id,
            name="Shared chair",
            category="chair",
            original_url=f"/media/assets/{suffix}.png",
            dim_length_cm=50,
            dim_width_cm=50,
            dim_height_cm=80,
        ))
        session.add(Project(id=project_id, user_id=user_id, title="Delete me"))
        session.add(CanvasPlacement(
            id=placement_id,
            project_id=project_id,
            asset_id=asset_id,
            width_px=100,
            height_px=100,
        ))
        session.add(RenderJob(
            id=job_id,
            project_id=project_id,
            prompt_raw="test",
            composite_url=storage.public_url(keys["composite"]),
            mask_url=storage.public_url(keys["mask"]),
            output_png_url=storage.public_url(keys["output"]),
            status="succeeded",
        ))
        session.commit()
    finally:
        session.close()
        engine.dispose()

    res = client.delete(f"/api/projects/{project_id}", headers=auth_headers)
    assert res.status_code == 204, res.text
    assert client.get(f"/api/projects/{project_id}", headers=auth_headers).status_code == 404

    engine, session = _sync_session(db_path)
    try:
        assert session.get(Project, project_id) is None
        assert session.get(CanvasPlacement, placement_id) is None
        assert session.get(RenderJob, job_id) is None
        assert session.get(UserAsset, asset_id) is not None
    finally:
        session.close()
        engine.dispose()

    root = Path(settings.storage_local_root).resolve()
    assert not (root / keys["composite"]).exists()
    assert not (root / keys["mask"]).exists()
    assert not (root / keys["output"]).exists()


def test_delete_project_rejects_foreign_owner(client, admin_headers, db_path):
    engine, session = _sync_session(db_path)
    try:
        project_id = f"proj-foreign-{uuid.uuid4().hex[:10]}"
        session.add(Project(
            id=project_id,
            user_id=_user_id(session, "user@booth.ai"),
            title="Owned by user",
        ))
        session.commit()
    finally:
        session.close()
        engine.dispose()
    assert client.delete(f"/api/projects/{project_id}", headers=admin_headers).status_code == 404


def test_delete_reference_nullifies_active_project_and_preserves_shared_file(
    client, admin_headers, auth_headers, db_path
):
    storage = get_storage()
    engine, session = _sync_session(db_path)
    try:
        user_id = _user_id(session, "user@booth.ai")
        suffix = uuid.uuid4().hex[:10]
        ref_id = f"ref-del-{suffix}"
        other_id = f"ref-shared-{suffix}"
        full_key = f"references/full/{suffix}.webp"
        thumb_key = f"references/thumbs/{suffix}.webp"
        for key in (full_key, thumb_key):
            asyncio.run(storage.save(key, b"webp", "image/webp"))

        session.add(CuratedReference(
            id=ref_id,
            image_url=storage.public_url(full_key),
            thumbnail_url=storage.public_url(thumb_key),
            category_slug="tech-minimalist",
            caption_text="To delete",
            status="approved",
        ))
        session.add(CuratedReference(
            id=other_id,
            image_url=storage.public_url(full_key),
            thumbnail_url=None,
            category_slug="tech-minimalist",
            caption_text="Shares full image",
            status="approved",
        ))
        session.add(Project(id=f"proj-ref-{suffix}", user_id=user_id, title="Uses ref", reference_id=ref_id))
        session.commit()
    finally:
        session.close()
        engine.dispose()

    assert client.delete(f"/api/admin/references/{ref_id}", headers=auth_headers).status_code == 403
    res = client.delete(f"/api/admin/references/{ref_id}", headers=admin_headers)
    assert res.status_code == 200, res.text

    engine, session = _sync_session(db_path)
    try:
        project = session.get(Project, f"proj-ref-{suffix}")
        assert project is not None
        assert project.reference_id is None
        assert session.get(CuratedReference, ref_id) is None
        assert session.get(CuratedReference, other_id) is not None
    finally:
        session.close()
        engine.dispose()

    root = Path(settings.storage_local_root).resolve()
    assert (root / full_key).exists()
    assert not (root / thumb_key).exists()


def test_delete_reference_with_missing_and_external_media(client, admin_headers, db_path):
    """DELETE referensi tetap 200 walau image_url eksternal/hilang/rusak (insiden /admin)."""
    engine, session = _sync_session(db_path)
    try:
        user_id = _user_id(session, "user@booth.ai")
        suffix = uuid.uuid4().hex[:10]
        external_id = f"ref-ext-{suffix}"
        missing_id = f"ref-missing-{suffix}"
        session.add(CuratedReference(
            id=external_id,
            image_url="https://cdn.example.com/booth/remote.jpg",
            thumbnail_url=None,
            category_slug="tech-minimalist",
            caption_text="External media",
            status="approved",
        ))
        session.add(CuratedReference(
            id=missing_id,
            image_url=f"/media/references/full/{suffix}-never-written.webp",
            thumbnail_url=f"/media/references/thumbs/{suffix}-never-written.webp",
            category_slug="tech-minimalist",
            caption_text="Missing local files",
            status="pending",
        ))
        session.add(Project(
            id=f"proj-ext-{suffix}", user_id=user_id, title="Uses external", reference_id=external_id
        ))
        session.commit()
    finally:
        session.close()
        engine.dispose()

    assert client.delete(
        f"/api/admin/references/{external_id}", headers=admin_headers
    ).status_code == 200
    assert client.delete(
        f"/api/admin/references/{missing_id}", headers=admin_headers
    ).status_code == 200
    assert client.delete(
        "/api/admin/references/00000000-0000-0000-0000-000000000000",
        headers=admin_headers,
    ).status_code == 404

    engine, session = _sync_session(db_path)
    try:
        assert session.get(CuratedReference, external_id) is None
        assert session.get(CuratedReference, missing_id) is None
        project = session.get(Project, f"proj-ext-{suffix}")
        assert project is not None
        assert project.reference_id is None
    finally:
        session.close()
        engine.dispose()


def test_legacy_email_token_no_longer_authenticates(client):
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer user@booth.ai"}).status_code == 401
    assert client.get("/api/projects", headers={"Authorization": "Bearer user@booth.ai"}).status_code == 401
