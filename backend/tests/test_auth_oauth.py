"""Registrasi mandiri + OAuth login (Google). Tanpa jaringan eksternal."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.routes.auth import _safe_next
from app.core.config import settings
from app.core.security import decode_access_token
from app.main import app


@pytest.fixture
def oauth_configured(monkeypatch):
    """Aktifkan kedua provider dengan kredensil dummy (tanpa jaringan)."""
    monkeypatch.setattr(settings, "google_client_id", "test-google-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-google-secret")
    monkeypatch.setattr(settings, "public_base_url", "https://imaging.apologets.com")


@pytest.fixture
def oauth_unconfigured(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", None)
    monkeypatch.setattr(settings, "google_client_secret", None)


def test_register_success_and_login():
    email = "pendatang@booth.ai"
    with TestClient(app) as client:
        res = client.post(
            "/api/auth/register",
            json={"name": "Pendatang", "email": email, "password": "rahasia123"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["role"] == "user"
    payload = decode_access_token(body["access_token"])
    assert payload is not None and payload["sub"] == email
    assert "token=" in res.headers["set-cookie"]

    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            data={"username": email, "password": "rahasia123"},
        )
    assert login.status_code == 200


def test_register_duplicate_email():
    with TestClient(app) as client:
        res = client.post(
            "/api/auth/register",
            json={"name": "Duplikat", "email": "user@booth.ai", "password": "rahasia123"},
        )
    assert res.status_code == 409


def test_register_validation():
    cases = [
        ({"name": "", "email": "a@b.co", "password": "rahasia123"}, "Nama"),
        ({"name": "X", "email": "bukan-email", "password": "rahasia123"}, "email"),
        ({"name": "X", "email": "x@booth.ai", "password": "123"}, "Password"),
    ]
    for payload, _ in cases:
        with TestClient(app) as client:
            res = client.post("/api/auth/register", json=payload)
        assert res.status_code == 400


def test_register_ignores_role_field():
    with TestClient(app) as client:
        res = client.post(
            "/api/auth/register",
            json={
                "name": "Calon Admin",
                "email": "calon-admin@booth.ai",
                "password": "rahasia123",
                "role": "admin",
            },
        )
    assert res.status_code == 200
    assert res.json()["role"] == "user"


def test_providers_endpoint(oauth_unconfigured):
    with TestClient(app) as client:
        res = client.get("/api/auth/providers")
    assert res.status_code == 200
    assert res.json() == {"google": False}


def test_oauth_login_unconfigured(oauth_unconfigured):
    with TestClient(app) as client:
        res = client.get("/api/auth/google/login", follow_redirects=False)
    assert res.status_code == 503


def test_oauth_login_redirect_sets_state(oauth_configured):
    with TestClient(app) as client:
        res = client.get(
            "/api/auth/google/login?next=/projects/new", follow_redirects=False
        )
    assert res.status_code == 302
    location = res.headers["location"]
    assert location.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "client_id=test-google-id" in location
    assert "state=" in location
    set_cookie = res.headers.get("set-cookie", "")
    assert "oauth_state=" in set_cookie
    assert "oauth_next=" in set_cookie


def test_oauth_unknown_provider_rejected(oauth_configured):
    with TestClient(app) as client:
        res = client.get("/api/auth/github/login", follow_redirects=False)
    assert res.status_code == 404


def test_oauth_callback_rejects_bad_state(oauth_configured):
    with TestClient(app) as client:
        res = client.get(
            "/api/auth/google/callback?code=abc&state=salah",
            follow_redirects=False,
        )
    assert res.status_code == 302
    assert res.headers["location"].startswith("/login?oauth=error")


def test_oauth_callback_denied_by_user(oauth_configured):
    with TestClient(app) as client:
        res = client.get(
            "/api/auth/google/callback?error=access_denied",
            follow_redirects=False,
        )
    assert res.status_code == 302
    assert "oauth=error" in res.headers["location"]


def test_session_token_requires_auth():
    with TestClient(app) as client:
        denied = client.get("/api/auth/session-token")
        assert denied.status_code == 401
        res = client.post(
            "/api/auth/login",
            data={"username": "user@booth.ai", "password": "demo-password"},
        )
        token = res.json()["access_token"]
        ok = client.get(
            "/api/auth/session-token",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert ok.status_code == 200
        assert decode_access_token(ok.json()["access_token"]) is not None


def test_safe_next_blocks_open_redirect_and_loop():
    assert _safe_next(None) == "/"
    assert _safe_next("") == "/"
    assert _safe_next("https://evil.example/") == "/"
    assert _safe_next("//evil.example/x") == "/"
    assert _safe_next("/login") == "/"
    assert _safe_next("/login?next=/") == "/"
    assert _safe_next("/projects/abc") == "/projects/abc"
