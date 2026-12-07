"""Fixtures backend: database SQLite terisolasi + kredensial eksternal dimatikan.

Aturan:
  * DB & storage hanya di tmp (tidak menulis repo/produksi).
  * `AI_RENDER_FORCE_MOCK=true` dan kredensial GPU/LLM dikosongkan, sehingga pytest
    TIDAK PERNAH menembak Replicate/LLM berbayar. Test provider eksternal memakai
    `httpx.MockTransport` (tanpa jaringan).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# --- Env HARUS diset sebelum app/app.config pertama kali diimpor ----------------
_TMP = Path(tempfile.mkdtemp(prefix="booth-tests-"))
_DB_PATH = _TMP / "test.db"
_STORAGE_ROOT = _TMP / "_storage"

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB_PATH}"
os.environ["STORAGE_BACKEND"] = "local"
os.environ["STORAGE_LOCAL_ROOT"] = str(_STORAGE_ROOT)
os.environ["ENVIRONMENT"] = "development"
os.environ["DEBUG"] = "false"

# Jangan biarkan konfigurasi lokal/produksi "bocor" ke test.
os.environ["GPU_RENDER_API_URL"] = ""
os.environ["GPU_RENDER_API_KEY"] = ""
os.environ["AI_RENDER_API_URL"] = ""
os.environ["AI_RENDER_API_KEY"] = ""
os.environ["MODEL_API_KEY"] = ""
os.environ["META_AI_BASE_URL"] = "https://api.meta.ai/v1"
os.environ["META_AI_IMAGE_MODEL"] = "muse-image-1.0"
os.environ["AI_RENDER_FORCE_MOCK"] = "true"
os.environ["LLM_API_URL"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["BG_REMOVAL_API_URL"] = ""
os.environ["BG_REMOVAL_API_KEY"] = ""
os.environ.pop("BOOTH_ALLOW_PRIVATE_URLS", None)

# --- Import app SETELAH env diset -------------------------------------------------
from fastapi.testclient import TestClient  # noqa: E402

from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db import models  # noqa: F401,E402  (registrasi metadata)
from app.db.base import Base  # noqa: E402
from app.db.models import CuratedReference, User, ReferenceCategory, AssetCategory  # noqa: E402
from app.main import app  # noqa: E402


def _bootstrap() -> None:
    """Buat skema + data dasar dengan engine sinkron (aman di luar event loop)."""
    sync_engine = create_engine(f"sqlite:///{_DB_PATH}", future=True)
    Base.metadata.create_all(sync_engine)
    with Session(sync_engine) as session:
        session.add_all(
            [
                User(
                    email="user@booth.ai",
                    name="Demo User",
                    password_hash=hash_password("demo-password"),
                    role="user",
                ),
                User(
                    email="admin@booth.ai",
                    name="Admin",
                    password_hash=hash_password("admin-password"),
                    role="admin",
                ),
            ]
        )
        for index in range(1, 4):
            session.add(
                CuratedReference(
                    id=f"ref-{index}",
                    image_url=f"/media/refs/ref-{index}.png",
                    thumbnail_url=f"/media/refs/ref-{index}.png",
                    category_slug="tech-minimalist",
                    style_tags='["minimal","tech"]',
                    color_palette='["#0ea5e9"]',
                    resolution="1024x1024",
                    caption_text=f"Referensi teknis minimalis {index}",
                    status="approved",
                    used_for_training=False,
                )
            )
        # Seed Taxonomy
        session.add_all([
            ReferenceCategory(dimension="style", slug="eco_wood", name="Eco-Wood / Natural", name_id="Eco-Wood / Natural"),
            AssetCategory(slug="furniture_seating", name="Furniture & Seating", name_id="Furnitur & Tempat Duduk", placement_zone="floor")
        ])
        session.commit()
    sync_engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _bootstrap_database():
    _bootstrap()
    yield
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    """Auth untuk user biasa."""
    return {"Authorization": f"Bearer {create_access_token('user@booth.ai', 'user')}"}

@pytest.fixture
def admin_headers() -> dict[str, str]:
    """Auth untuk admin."""
    return {"Authorization": f"Bearer {create_access_token('admin@booth.ai', 'admin')}"}


@pytest.fixture(scope="session")
def db_path() -> Path:
    return _DB_PATH