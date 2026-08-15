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
# _cache_key — rounding / collapsing behaviour
# ---------------------------------------------------------------------------


def test_cache_key_rounds_to_2dp():
    """Two bboxes within 0.005° of each other must produce identical cache keys."""
    from services.osm_service import _cache_key

    bbox_a = (3.3551, 6.4301, 3.4549, 6.5099)
    bbox_b = (3.3549, 6.4299, 3.4551, 6.5101)
    assert _cache_key(bbox_a, "hospital") == _cache_key(bbox_b, "hospital"), (
        "Bboxes within 0.01° should collapse to the same cache key"
    )


def test_cache_key_differs_for_different_amenity():
    """Same bbox but different amenity must produce different cache keys."""
    from services.osm_service import _cache_key

    bbox = (3.355, 6.43, 3.455, 6.51)
    assert _cache_key(bbox, "hospital") != _cache_key(bbox, "school")


def test_cache_key_differs_for_far_apart_bboxes():
    """Bboxes more than 0.005° apart should produce different cache keys."""
    from services.osm_service import _cache_key

    bbox_a = (3.355, 6.43, 3.455, 6.51)
    bbox_b = (3.450, 6.52, 3.550, 6.60)
    assert _cache_key(bbox_a, "hospital") != _cache_key(bbox_b, "hospital")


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
