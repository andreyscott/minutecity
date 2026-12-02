"""
Unit tests for the /analyze router.

Uses FastAPI's TestClient with USE_MOCK_DATA=1 so no real OSM network
calls are made. All tests run synchronously (ASGI test transport).
"""

import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from main import app
from tests.test_accessibility import _generate_mock_data


@pytest.fixture(autouse=True)
def mock_fetch_osm_data():
    """Mock the fetch_osm_data dependency for all router tests."""
    async def _mock_fetch(bbox, amenity):
        # Return (data, cached) tuple to match the updated fetch_osm_data signature
        return _generate_mock_data(bbox, amenity), False

    with patch("routers.analyze.fetch_osm_data", side_effect=_mock_fetch):
        yield

client = TestClient(app)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

VALID_PAYLOAD = {
    "bbox": [-0.1126, 51.5027, -0.0926, 51.5227],
    "amenity": "hospital",
    "walk_minutes": 15,
    "walking_speed_kmh": 5.0,
}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def test_health_endpoint():
    """GET /health must return 200 with status ok."""
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_root_endpoint():
    """GET / must return 200 with API metadata."""
    res = client.get("/")
    assert res.status_code == 200
    body = res.json()
    assert "name" in body
    assert "version" in body


# ---------------------------------------------------------------------------
# Validation — 422 cases
# ---------------------------------------------------------------------------


def test_analyze_missing_bbox():
    """Missing bbox field → 422."""
    res = client.post("/analyze", json={"amenity": "hospital"})
    assert res.status_code == 422


def test_analyze_missing_amenity():
    """Missing amenity field → 422."""
    res = client.post("/analyze", json={"bbox": [-0.1126, 51.5027, -0.0926, 51.5227]})
    assert res.status_code == 422


def test_analyze_invalid_amenity():
    """Unsupported amenity → 422."""
    payload = {**VALID_PAYLOAD, "amenity": "casino"}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert any("casino" in str(d) for d in (detail if isinstance(detail, list) else [detail]))


def test_analyze_bbox_too_large():
    """bbox spanning > 0.5 degrees → 422."""
    payload = {**VALID_PAYLOAD, "bbox": [-1.0, 51.0, 0.0, 52.0]}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 422


def test_analyze_bbox_min_lon_gt_max_lon():
    """minLon >= maxLon → 422."""
    payload = {**VALID_PAYLOAD, "bbox": [-0.08, 51.5027, -0.12, 51.5227]}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 422


def test_analyze_bbox_invalid_latitude():
    """Latitude out of range → 422."""
    payload = {**VALID_PAYLOAD, "bbox": [-0.1126, -95.0, -0.0926, 51.5227]}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 422


def test_analyze_walk_minutes_out_of_range():
    """walk_minutes < 5 → 422."""
    payload = {**VALID_PAYLOAD, "walk_minutes": 2}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 422


def test_analyze_walking_speed_out_of_range():
    """walking_speed_kmh > 15 → 422."""
    payload = {**VALID_PAYLOAD, "walking_speed_kmh": 25.0}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 422


# ---------------------------------------------------------------------------
# Success — mock data
# ---------------------------------------------------------------------------


def test_analyze_success_mock():
    """With USE_MOCK_DATA=1, the endpoint must return a valid AnalyzeResponse."""
    res = client.post("/analyze", json=VALID_PAYLOAD)
    assert res.status_code == 200, res.text

    body = res.json()

    # Top-level fields
    assert "score" in body
    assert "grade" in body
    assert "summary" in body
    assert "isochrone_geojson" in body
    assert "amenity_geojson" in body
    assert "residential_geojson" in body
    assert "elapsed_ms" in body
    assert "cached" in body

    # Score is a float in [0, 100]
    assert 0.0 <= body["score"] <= 100.0

    # Grade is one of A-F
    assert body["grade"] in {"A", "B", "C", "D", "F"}

    # Performance fields
    assert isinstance(body["elapsed_ms"], int)
    assert isinstance(body["cached"], bool)
    assert body["cached"] is False  # fresh mock result

    # GeoJSON collections have the right type
    for key in ("isochrone_geojson", "amenity_geojson", "residential_geojson"):
        assert body[key]["type"] == "FeatureCollection"
        assert isinstance(body[key]["features"], list)


@pytest.mark.parametrize(
    "amenity",
    ["hospital", "school", "pharmacy", "supermarket", "park", "library"],
)
def test_analyze_all_amenity_types(amenity: str):
    """All six supported amenity types should return 200."""
    payload = {**VALID_PAYLOAD, "amenity": amenity}
    res = client.post("/analyze", json=payload)
    assert res.status_code == 200, f"Failed for amenity={amenity}: {res.text}"


def test_analyze_summary_fields():
    """Summary block must contain all expected keys with correct types."""
    res = client.post("/analyze", json=VALID_PAYLOAD)
    assert res.status_code == 200
    summary = res.json()["summary"]

    int_fields = ["total_residential_buildings", "covered_buildings", "amenity_count", "walk_minutes"]
    float_fields = ["coverage_pct", "walking_speed_kmh"]
    str_fields = ["amenity_type", "amenity_label"]

    for f in int_fields:
        assert isinstance(summary[f], int), f"{f} should be int"
    for f in float_fields:
        assert isinstance(summary[f], (int, float)), f"{f} should be numeric"
    for f in str_fields:
        assert isinstance(summary[f], str), f"{f} should be str"


def test_analyze_elapsed_ms_non_negative():
    """elapsed_ms must be a non-negative integer."""
    res = client.post("/analyze", json=VALID_PAYLOAD)
    assert res.status_code == 200
    elapsed = res.json()["elapsed_ms"]
    assert isinstance(elapsed, int)
    assert elapsed >= 0


def test_cache_info_endpoint():
    """GET /cache-info must return a valid cache state dict."""
    res = client.get("/cache-info")
    assert res.status_code == 200
    body = res.json()
    assert "entries" in body
    assert "max_entries" in body
    assert "keys" in body
    assert isinstance(body["entries"], int)
    assert isinstance(body["max_entries"], int)
    assert isinstance(body["keys"], list)


def test_analyze_region_not_covered_returns_404():
    from services.osm_service import RegionNotCoveredError

    async def _raise(bbox, amenity):
        raise RegionNotCoveredError("No OpenStreetMap data is loaded for this area.")

    with patch("routers.analyze.fetch_osm_data", side_effect=_raise):
        res = client.post("/analyze", json=VALID_PAYLOAD)
    assert res.status_code == 404
    assert "No OpenStreetMap data" in res.json()["detail"]


def test_regions_endpoint_lists_regions():
    res = client.get("/regions")
    assert res.status_code == 200
    assert isinstance(res.json(), list)


# ---------------------------------------------------------------------------
# /analyze/overview
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_fetch_all():
    async def _mock_fetch_all(bbox):
        data = _generate_mock_data(bbox, "hospital")
        from services.osm_service import AMENITY_TAGS

        return {
            "graph": data["graph"],
            "residential_gdf": data["residential_gdf"],
            "amenities_by_type": {a: data["amenities_gdf"] for a in AMENITY_TAGS},
        }, True

    with patch("routers.analyze.fetch_osm_data_all", side_effect=_mock_fetch_all):
        yield


OVERVIEW_PAYLOAD = {k: v for k, v in VALID_PAYLOAD.items() if k != "amenity"}


def test_overview_success(mock_fetch_all):
    res = client.post("/analyze/overview", json=OVERVIEW_PAYLOAD)
    assert res.status_code == 200
    body = res.json()
    assert 0 <= body["score"] <= 100
    assert body["grade"] in {"A", "B", "C", "D", "F"}
    assert body["cached"] is True
    assert [p["amenity_type"] for p in body["per_amenity"]] == body["amenity_types"]
    assert len(body["amenity_types"]) == 6
    assert {p["amenity_label"] for p in body["per_amenity"]} >= {"Hospitals", "Libraries"}
    assert sum(body["distribution"]) == body["total_residential_buildings"]


def test_overview_rejects_bad_bbox(mock_fetch_all):
    res = client.post("/analyze/overview", json={**OVERVIEW_PAYLOAD, "bbox": [1, 1, 0, 0]})
    assert res.status_code == 422


def test_overview_region_not_covered_returns_404():
    from services.osm_service import RegionNotCoveredError

    async def _raise(bbox):
        raise RegionNotCoveredError("No OpenStreetMap data is loaded for this area.")

    with patch("routers.analyze.fetch_osm_data_all", side_effect=_raise):
        res = client.post("/analyze/overview", json=OVERVIEW_PAYLOAD)
    assert res.status_code == 404
