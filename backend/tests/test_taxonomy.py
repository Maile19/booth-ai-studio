import pytest

from app.api.routes.taxonomy import count_approved_slugs


def test_get_taxonomy(client):
    response = client.get("/api/taxonomy/reference-categories")
    assert response.status_code == 200
    assert "style" in response.json()


def test_get_asset_categories(client):
    response = client.get("/api/taxonomy/asset-categories")
    assert response.status_code == 200
    assert len(response.json()) > 0


def test_count_approved_slugs_counts_every_dimension():
    rows = [
        ("legacy_style", '["eco_wood", "fashion_beauty"]'),
        ("industrial_raw", '["industrial_raw", "fnb_culinary", "industrial_raw"]'),
        ("tech-minimalist", None),  # legacy: fallback ke category_slug
        ("minimalist_scandi", "bukan-json"),
    ]

    counts = count_approved_slugs(rows)

    assert counts == {
        "eco_wood": 1,
        "fashion_beauty": 1,
        "industrial_raw": 1,
        "fnb_culinary": 1,
        "tech-minimalist": 1,
        "minimalist_scandi": 1,
    }