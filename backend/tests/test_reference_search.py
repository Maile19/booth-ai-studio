"""Pencarian bertingkat GET /api/references?q=...

Tier 0 frasa utuh -> Tier 1 semua-token AND -> Tier 2 salah-satu-token OR
(stopword generik booth diabaikan), diurut rank, created_at DESC, id DESC.
Query satu token identik dengan perilaku lama.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from app.api.routes.references import _significant_tokens
from app.db.models import CuratedReference


@pytest.fixture
def tiered_rows(db_path):
    """3 baris marker: tier0 (frasa utuh), tier1 (AND), tier2 (OR)."""
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    marker = f"zxq{uuid.uuid4().hex[:8]}"
    now = datetime.utcnow()
    rows = [
        ("exact", f"{marker} curved pavilion showcase", None),
        ("andmatch", f"{marker} curved entrance", "open pavilion layout with seating"),
        ("ormatch", f"{marker} minimal stand", None),
    ]
    with Session(engine) as session:
        for idx, (suffix, caption, blueprint) in enumerate(rows):
            session.add(
                CuratedReference(
                    id=f"{marker}-{suffix}",
                    image_url=f"/media/refs/{marker}-{idx}.png",
                    category_slug="eco_wood",
                    style_tags='["eco_wood"]',
                    color_palette="[]",
                    resolution="800x600",
                    caption_text=caption,
                    status="approved",
                    used_for_training=False,
                    category_slugs='["eco_wood"]',
                    prompt_blueprint=blueprint,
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
                delete(CuratedReference).where(
                    CuratedReference.caption_text.like(f"{marker}%")
                )
            )
            session.commit()
        engine.dispose()


def test_significant_tokens_strip_stopwords_and_punctuation():
    assert _significant_tokens("Booth Exhibition Curved") == ["curved"]
    assert _significant_tokens("eco wood") == ["eco", "wood"]
    assert _significant_tokens("trade show display stand") == []
    assert _significant_tokens("booth") == []
    assert _significant_tokens("  ") == []


def test_ranked_search_orders_tiers(client, tiered_rows):
    data = client.get(
        "/api/references", params={"q": f"{tiered_rows} curved pavilion"}
    ).json()
    assert data["total"] == 3
    assert [item["id"] for item in data["items"]] == [
        f"{tiered_rows}-exact",
        f"{tiered_rows}-andmatch",
        f"{tiered_rows}-ormatch",
    ]


def test_ranked_search_paginates_ranked_set(client, tiered_rows):
    page_one = client.get(
        "/api/references",
        params={"q": f"{tiered_rows} curved pavilion", "limit": 2, "page": 1},
    ).json()
    assert [item["id"] for item in page_one["items"]] == [
        f"{tiered_rows}-exact",
        f"{tiered_rows}-andmatch",
    ]
    assert page_one["total"] == 3
    assert page_one["page"] == 1
    page_two = client.get(
        "/api/references",
        params={"q": f"{tiered_rows} curved pavilion", "limit": 2, "page": 2},
    ).json()
    assert [item["id"] for item in page_two["items"]] == [f"{tiered_rows}-ormatch"]
    assert page_two["total"] == 3
    assert page_two["page"] == 2


def test_single_token_query_matches_legacy_subset(client, tiered_rows):
    """Satu token: himpunan hasil sama dengan LIKE frasa tunggal (perilaku lama)."""
    data = client.get("/api/references", params={"q": tiered_rows}).json()
    assert data["total"] == 3
    assert {item["id"] for item in data["items"]} == {
        f"{tiered_rows}-exact",
        f"{tiered_rows}-andmatch",
        f"{tiered_rows}-ormatch",
    }
