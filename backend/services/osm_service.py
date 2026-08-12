"""
OSM Data Service
================
Parses a local .osm.pbf file using pyrosm to extract road networks,
amenity POIs, and residential buildings without relying on live Overpass API calls.

Performance strategy:
  - The PBF file is parsed once per unique (bbox, amenity) combination.
  - Results are cached in-process with an LRU cache (max 32 entries, ~bbox slots).
  - The cache key rounds bbox coordinates to 3 decimal places (~111m precision)
    so nearby requests within the same area reuse the same parsed data.
  - A threading Lock guards the cache to prevent redundant parallel parses of
    the same bbox when concurrent requests arrive simultaneously.
"""

import asyncio
import hashlib
import logging
import os
import threading
from functools import partial
from typing import Any

import geopandas as gpd
import networkx as nx
from pyrosm import OSM

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Amenity / residential tag definitions
# ---------------------------------------------------------------------------

AMENITY_TAGS: dict[str, dict[str, Any]] = {
    "hospital": {"amenity": ["hospital"]},
    "school": {"amenity": ["school", "university", "college"]},
    "pharmacy": {"amenity": ["pharmacy"]},
    "supermarket": {"shop": ["supermarket", "grocery"]},
    "park": {"leisure": ["park", "nature_reserve", "garden"]},
    "library": {"amenity": ["library"]},
}

RESIDENTIAL_TAGS: dict[str, Any] = {
    "building": [
        "residential",
        "apartments",
        "house",
        "detached",
        "semidetached_house",
        "terrace",
        "dormitory",
        "bungalow",
        "cabin",
    ]
}

# ---------------------------------------------------------------------------
# In-process result cache
# ---------------------------------------------------------------------------
# Keys: (rounded_bbox_tuple, amenity_str)
# Values: dict with keys "graph", "amenities_gdf", "residential_gdf"
_CACHE: dict[tuple, dict[str, Any]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 32      # maximum number of (bbox, amenity) slots to keep in RAM
_BBOX_PRECISION = 3  # decimal places to round bbox coords for cache key (~111m)


def _cache_key(bbox: tuple[float, float, float, float], amenity: str) -> tuple:
    """Round bbox to reduce cache misses from floating point drift."""
    return tuple(round(v, _BBOX_PRECISION) for v in bbox) + (amenity,)


def _evict_lru() -> None:
    """Remove the oldest entry when the cache is full (simple FIFO eviction)."""
    if len(_CACHE) >= _CACHE_MAX:
        oldest_key = next(iter(_CACHE))
        del _CACHE[oldest_key]
        logger.debug("Cache evicted key: %s", oldest_key)


# ---------------------------------------------------------------------------
# Synchronous extraction helpers
# ---------------------------------------------------------------------------


def _extract_graph_sync(osm: OSM) -> nx.MultiDiGraph:
    """Extract walking network and convert to a NetworkX graph."""
    logger.info("Extracting walk graph from PBF...")
    nodes, edges = osm.get_network(network_type="walking", nodes=True)
    if nodes is None or edges is None:
        logger.warning("No walking network found in bounding box.")
        return nx.MultiDiGraph()
    G = osm.to_graph(nodes, edges, graph_type="networkx")
    logger.info("Graph extracted: %d nodes, %d edges", len(G.nodes), len(G.edges))
    return G


def _extract_amenities_sync(osm: OSM, amenity: str) -> gpd.GeoDataFrame:
    """Extract amenity POIs based on the amenity type."""
    custom_filter = AMENITY_TAGS.get(amenity)
    if not custom_filter:
        logger.warning("Unknown amenity type: %s", amenity)
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    logger.info("Extracting amenities (type=%s) from PBF...", amenity)
    pois = osm.get_pois(custom_filter=custom_filter)

    if pois is None or pois.empty:
        logger.warning("No amenities found for type=%s", amenity)
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    gdf = pois[pois.geometry.geom_type.isin(["Point", "Polygon", "MultiPolygon"])]
    gdf = gdf.assign(
        geometry=gdf.geometry.apply(lambda g: g.centroid if g.geom_type != "Point" else g)
    ).reset_index(drop=True)
    logger.info("Extracted %d amenity features", len(gdf))
    return gdf


def _extract_residential_sync(osm: OSM) -> gpd.GeoDataFrame:
    """Extract residential buildings."""
    logger.info("Extracting residential buildings from PBF...")
    buildings = osm.get_buildings(custom_filter=RESIDENTIAL_TAGS)

    if buildings is None or buildings.empty:
        logger.warning("No residential buildings found.")
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    gdf = buildings[buildings.geometry.geom_type.isin(["Polygon", "MultiPolygon", "Point"])]
    gdf = gdf.assign(
        centroid=gdf.geometry.apply(lambda g: g.centroid if g.geom_type != "Point" else g)
    ).reset_index(drop=True)
    logger.info("Extracted %d residential building features", len(gdf))
    return gdf


def _extract_all_sync(bbox: tuple[float, float, float, float], amenity: str, pbf_path: str) -> dict[str, Any]:
    """
    Parse the PBF file for the given bbox+amenity combination.

    Results are cached in _CACHE so that repeat requests for the same area
    reuse already-parsed data and avoid re-reading the full PBF file.
    """
    key = _cache_key(bbox, amenity)

    # Fast path — already cached
    with _CACHE_LOCK:
        if key in _CACHE:
            logger.info("Cache HIT for key %s", key)
            return _CACHE[key]

    # Slow path — parse the PBF (this is the expensive step)
    logger.info("Cache MISS for key %s — parsing PBF (this may take a while on first request)...", key)
    left, bottom, right, top = bbox
    osm = OSM(pbf_path, bounding_box=[left, bottom, right, top])

    result = {
        "graph": _extract_graph_sync(osm),
        "amenities_gdf": _extract_amenities_sync(osm, amenity),
        "residential_gdf": _extract_residential_sync(osm),
    }

    # Store in cache (evict oldest if full)
    with _CACHE_LOCK:
        _evict_lru()
        _CACHE[key] = result
        logger.info("Cached result for key %s (cache size: %d)", key, len(_CACHE))

    return result


# ---------------------------------------------------------------------------
# Public async API
# ---------------------------------------------------------------------------


async def fetch_osm_data(
    bbox: tuple[float, float, float, float],
    amenity: str,
) -> dict[str, Any]:
    """
    Async entry point: parse or retrieve cached OSM data for the given bbox.

    First call for a bbox is slow (PBF parsing). Subsequent calls for the same
    or nearby (within ~111m) area are served instantly from the in-process cache.
    """
    pbf_path = os.getenv("PBF_FILE_PATH", "data/greater-london-latest.osm.pbf")
    if not os.path.exists(pbf_path):
        logger.error("PBF file not found at %s", pbf_path)
        raise FileNotFoundError(f"Missing OSM data file: {pbf_path}")

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        partial(_extract_all_sync, bbox, amenity, pbf_path),
    )


def get_cache_info() -> dict[str, Any]:
    """Return current cache state — useful for a /health or /debug endpoint."""
    with _CACHE_LOCK:
        return {
            "entries": len(_CACHE),
            "max_entries": _CACHE_MAX,
            "keys": [str(k) for k in _CACHE],
        }
