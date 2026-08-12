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
# Future Pyrosm Tests
# ---------------------------------------------------------------------------
# Pyrosm extraction tests (using a tiny sample .pbf) would go here.
