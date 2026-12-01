"""
Unit tests for services/osm_service.py.

These tests exercise pure Python logic (AMENITY_TAGS coverage, mock data
generation, async fetch routing) without making any real network requests.
"""

import os

os.environ.setdefault("USE_MOCK_DATA", "1")

import asyncio

import geopandas as gpd
import pytest
from shapely.geometry import Point

from services.osm_service import (
    AMENITY_TAGS,
    RESIDENTIAL_TAGS,
)


# ---------------------------------------------------------------------------
# AMENITY_TAGS coverage
# ---------------------------------------------------------------------------

SUPPORTED_AMENITIES = ["hospital", "school", "pharmacy", "supermarket", "park", "library"]


def test_amenity_tags_all_present():
    """Every supported amenity must have an entry in AMENITY_TAGS."""
    for amenity in SUPPORTED_AMENITIES:
        assert amenity in AMENITY_TAGS, f"'{amenity}' missing from AMENITY_TAGS"


def test_amenity_tags_are_non_empty_dicts():
    """Each AMENITY_TAGS entry must be a non-empty dict."""
    for key, tags in AMENITY_TAGS.items():
        assert isinstance(tags, dict) and tags, f"Tags for '{key}' must be a non-empty dict"


def test_residential_tags_has_building_key():
    """RESIDENTIAL_TAGS must contain a 'building' key with a non-empty list."""
    assert "building" in RESIDENTIAL_TAGS
    assert isinstance(RESIDENTIAL_TAGS["building"], list)
    assert len(RESIDENTIAL_TAGS["building"]) > 0


# ---------------------------------------------------------------------------
# _cache_key — grid snapping behaviour
# ---------------------------------------------------------------------------


def test_cache_key_collapses_nearby_bboxes():
    """Bboxes inside the same 0.01° grid cells must share one cache key."""
    from services.osm_service import _cache_key

    bbox_a = (3.3551, 6.4301, 3.4549, 6.5099)
    bbox_b = (3.3599, 6.4399, 3.4501, 6.5001)
    assert _cache_key(bbox_a) == _cache_key(bbox_b)


def test_cache_key_snaps_outward():
    """The snapped bbox must always contain the requested bbox."""
    from services.osm_service import _cache_key

    bbox = (3.355, 6.43, 3.455, 6.51)
    snapped = _cache_key(bbox)
    assert snapped == (3.35, 6.43, 3.46, 6.51)
    assert snapped[0] <= bbox[0] and snapped[1] <= bbox[1]
    assert snapped[2] >= bbox[2] and snapped[3] >= bbox[3]


def test_cache_key_differs_for_far_apart_bboxes():
    from services.osm_service import _cache_key

    assert _cache_key((3.355, 6.43, 3.455, 6.51)) != _cache_key((3.450, 6.52, 3.550, 6.60))


# ---------------------------------------------------------------------------
# Region resolution
# ---------------------------------------------------------------------------


def test_region_name_strips_bbox_and_extension():
    from services.osm_service import _region_name

    assert _region_name("data/abuja_7.234,8.909_7.745,9.22.osm.pbf") == "abuja"
    assert _region_name("data/lagos.pbf") == "lagos"


def test_resolve_region_prefers_smallest_covering(monkeypatch):
    from services import osm_service as svc

    big = svc.Region("country", "big.pbf", (0.0, 0.0, 10.0, 10.0))
    small = svc.Region("city", "small.pbf", (3.0, 6.0, 4.0, 7.0))
    monkeypatch.setattr(svc, "_REGIONS", [big, small])
    assert svc.resolve_region((3.3, 6.4, 3.5, 6.5)).name == "city"
    assert svc.resolve_region((5.0, 5.0, 5.1, 5.1)).name == "country"


def test_resolve_region_raises_when_uncovered(monkeypatch):
    from services import osm_service as svc

    monkeypatch.setattr(svc, "_REGIONS", [svc.Region("city", "x.pbf", (3.0, 6.0, 4.0, 7.0))])
    monkeypatch.delenv("PBF_FILE_PATH", raising=False)
    with pytest.raises(svc.RegionNotCoveredError):
        svc.resolve_region((-0.15, 51.48, -0.05, 51.53))


# ---------------------------------------------------------------------------
# AreaData — per-amenity filtering and clipping (no PBF needed)
# ---------------------------------------------------------------------------


def _area():
    from services.accessibility import WalkNetwork
    from services.osm_service import AreaData

    pois = gpd.GeoDataFrame(
        {
            "amenity": ["hospital", "school", None, "hospital"],
            "shop": [None, None, "supermarket", None],
            "geometry": [Point(0.1, 0.1), Point(0.2, 0.2), Point(0.3, 0.3), Point(5, 5)],
        },
        crs="EPSG:4326",
    )
    res = gpd.GeoDataFrame(
        {"building": ["house", "house"], "geometry": [Point(0.1, 0.1), Point(5, 5)]},
        crs="EPSG:4326",
    )
    res["centroid"] = res.geometry
    return AreaData("test", (0, 0, 10, 10), WalkNetwork.empty(), pois, res)


def test_area_filters_by_amenity_and_bbox():
    area = _area()
    bbox = (0.0, 0.0, 1.0, 1.0)
    assert len(area.amenities("hospital", bbox)) == 1
    assert len(area.amenities("school", bbox)) == 1
    assert len(area.amenities("supermarket", bbox)) == 1
    assert len(area.amenities("library", bbox)) == 0
    assert len(area.amenities("hospital", (0, 0, 10, 10))) == 2


def test_area_clips_residential_to_bbox():
    area = _area()
    assert len(area.residential((0.0, 0.0, 1.0, 1.0))) == 1


def test_combined_poi_filter_covers_every_amenity():
    from services.osm_service import _combined_poi_filter

    combined = _combined_poi_filter()
    for tags in AMENITY_TAGS.values():
        for key, values in tags.items():
            assert set(values) <= set(combined[key])


# ---------------------------------------------------------------------------
# get_cache_info — return structure
# ---------------------------------------------------------------------------


def test_get_cache_info_structure():
    """get_cache_info() must always return a dict with entries, max_entries, keys."""
    from services.osm_service import get_cache_info

    info = get_cache_info()
    assert isinstance(info, dict)
    assert "entries" in info
    assert "max_entries" in info
    assert "keys" in info
    assert isinstance(info["entries"], int)
    assert isinstance(info["max_entries"], int)
    assert isinstance(info["keys"], list)
    assert info["entries"] >= 0
    assert info["max_entries"] > 0


def test_get_cache_info_entries_consistent():
    """entries count must match the length of the keys list."""
    from services.osm_service import get_cache_info

    info = get_cache_info()
    assert info["entries"] == len(info["keys"])


# ---------------------------------------------------------------------------
# Future Pyrosm Tests
# ---------------------------------------------------------------------------
# Pyrosm extraction tests (using a tiny sample .pbf) would go here.
