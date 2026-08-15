"""
OSM Data Service
================
Parses a local .osm.pbf file using pyrosm to extract road networks,
amenity POIs, and residential buildings — no live network calls.

Performance design:
  - A (bbox_key, amenity) -> result dict LRU cache (OrderedDict) avoids
    re-parsing the PBF.  Every cache hit moves the entry to the "most
    recently used" tail, so eviction always removes the coldest entry.
  - A threading.Lock doubles as a thundering-herd guard: a second request
    for the same cold key will find the first result already stored by the
    time it acquires the lock, turning a duplicate parse into a cache hit.
  - The three pyrosm extractions (network, POIs, buildings) run in parallel
    threads via the shared _PBF_EXECUTOR, cutting the per-request parse time
    roughly in half compared to sequential execution.
  - bbox coords are rounded to 2 d.p. (~1.1 km) before hashing so that
    nearby identical requests collapse to the same cache slot.
"""

import asyncio
import atexit
import logging
import os
import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from typing import Any

import geopandas as gpd
import networkx as nx
from pyrosm import OSM

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tag definitions
# ---------------------------------------------------------------------------

AMENITY_TAGS: dict[str, dict[str, Any]] = {
    "hospital":    {"amenity": ["hospital"]},
    "school":      {"amenity": ["school", "university", "college"]},
    "pharmacy":    {"amenity": ["pharmacy"]},
    "supermarket": {"shop":    ["supermarket", "grocery"]},
    "park":        {"leisure": ["park", "nature_reserve", "garden"]},
    "library":     {"amenity": ["library"]},
}

RESIDENTIAL_TAGS: dict[str, Any] = {
    "building": [
        "residential", "apartments", "house", "detached",
        "semidetached_house", "terrace", "dormitory", "bungalow", "cabin",
    ]
}

# ---------------------------------------------------------------------------
# In-process LRU cache (OrderedDict — most-recent at tail)
# ---------------------------------------------------------------------------

_CACHE: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 32
_BBOX_PRECISION = 2      # ~1.1 km grid — wider than before, more cache hits


def _cache_key(bbox: tuple[float, float, float, float], amenity: str) -> tuple:
    return tuple(round(v, _BBOX_PRECISION) for v in bbox) + (amenity,)


def _evict_lru() -> None:
    """Remove the *least-recently-used* entry when at capacity.

    OrderedDict preserves insertion / move order; the *first* item is the
    oldest (LRU), so ``popitem(last=False)`` is an O(1) eviction.
    """
    if len(_CACHE) >= _CACHE_MAX:
        evicted_key, _ = _CACHE.popitem(last=False)
        logger.debug("Cache evicted (LRU): %s", evicted_key)


# ---------------------------------------------------------------------------
# Synchronous extraction helpers  (each runs in its own thread)
# ---------------------------------------------------------------------------


def _extract_graph(osm: OSM) -> nx.MultiDiGraph:
    nodes, edges = osm.get_network(network_type="walking", nodes=True)
    if nodes is None or edges is None:
        logger.warning("No walking network found in bounding box.")
        return nx.MultiDiGraph()
    G = osm.to_graph(nodes, edges, graph_type="networkx")
    logger.info("Graph: %d nodes, %d edges", len(G.nodes), len(G.edges))
    return G


def _extract_amenities(osm: OSM, amenity: str) -> gpd.GeoDataFrame:
    custom_filter = AMENITY_TAGS.get(amenity)
    if not custom_filter:
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    pois = osm.get_pois(custom_filter=custom_filter)
    if pois is None or pois.empty:
        logger.warning("No amenities for type=%s", amenity)
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    gdf = pois[pois.geometry.geom_type.isin(["Point", "Polygon", "MultiPolygon"])]
    gdf = gdf.assign(
        geometry=gdf.geometry.apply(
            lambda g: g.centroid if g.geom_type != "Point" else g
        )
    ).reset_index(drop=True)
    logger.info("Amenities (%s): %d features", amenity, len(gdf))
    return gdf


def _extract_residential(osm: OSM) -> gpd.GeoDataFrame:
    buildings = osm.get_buildings(custom_filter=RESIDENTIAL_TAGS)
    if buildings is None or buildings.empty:
        logger.warning("No residential buildings found.")
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    gdf = buildings[buildings.geometry.geom_type.isin(["Polygon", "MultiPolygon", "Point"])]
    gdf = gdf.assign(
        centroid=gdf.geometry.apply(
            lambda g: g.centroid if g.geom_type != "Point" else g
        )
    ).reset_index(drop=True)
    logger.info("Residential buildings: %d features", len(gdf))
    return gdf


# ---------------------------------------------------------------------------
# Parallel extraction orchestrator
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Thread pools
# ---------------------------------------------------------------------------

# _PBF_EXECUTOR runs the three parallel OSM extractions (graph / amenities /
# buildings). Keeping it separate from the orchestrator means sub-tasks always
# have slots available, preventing the deadlock that occurred when
# _extract_all_sync ran *inside* the same pool it submitted work to.
_PBF_EXECUTOR = ThreadPoolExecutor(
    max_workers=6,           # 3 sub-tasks × up to 2 concurrent parses
    thread_name_prefix="pbf-worker",
)

# _PARSE_ORCHESTRATOR is a tiny pool that runs _extract_all_sync itself.
# It only blocks waiting for sub-task futures — never occupying sub-task slots.
_PARSE_ORCHESTRATOR = ThreadPoolExecutor(
    max_workers=2,           # allow 2 concurrent parse orchestrations
    thread_name_prefix="pbf-orchestrator",
)

# Semaphore: cap the number of concurrent PBF parses at 2.
# A third simultaneous request will block here (holding no executor slots)
# rather than causing thread starvation inside the pools.
_PARSE_SEMAPHORE = threading.Semaphore(2)

_IN_PROGRESS: dict[tuple, threading.Event] = {}

# Cleanly drain both executors on process exit so no threads are orphaned.
atexit.register(lambda: _PBF_EXECUTOR.shutdown(wait=False))
atexit.register(lambda: _PARSE_ORCHESTRATOR.shutdown(wait=False))


def _extract_all_sync(
    bbox: tuple[float, float, float, float],
    amenity: str,
    pbf_path: str,
) -> tuple[dict[str, Any], bool]:
    """Parse the PBF file and return (result_dict, cache_hit).

    The three pyrosm queries run in parallel using the shared _PBF_EXECUTOR,
    which cuts wall-clock time by ~40-60 % on multi-core machines.

    Thread-safety:
      - _PARSE_SEMAPHORE caps concurrent parses at 2, so a third request
        blocks here (holding no executor slots) instead of causing starvation.
      - Thundering-herd guard: requests for a key that is currently being
        parsed will wait on a threading.Event instead of starting a duplicate
        parse.
    """
    key = _cache_key(bbox, amenity)

    with _CACHE_LOCK:
        if key in _CACHE:
            logger.info("Cache HIT  %s", key)
            _CACHE.move_to_end(key)        # mark as most-recently-used
            return _CACHE[key], True

        # Thundering-herd guard: if someone else is already parsing this key,
        # get their event to wait on.
        if key in _IN_PROGRESS:
            event = _IN_PROGRESS[key]
            wait_for_parse = True
        else:
            event = threading.Event()
            _IN_PROGRESS[key] = event
            wait_for_parse = False

    # If another thread is parsing our key, just wait for it to finish
    if wait_for_parse:
        logger.info("Cache MISS %s — waiting for in-progress parse to finish...", key)
        event.wait()
        with _CACHE_LOCK:
            if key in _CACHE:
                logger.info("Cache HIT (post-wait) %s", key)
                _CACHE.move_to_end(key)
                return _CACHE[key], True
        # If the other thread failed and didn't cache, we recursively retry
        return _extract_all_sync(bbox, amenity, pbf_path)

    # We are the designated parser for this key.
    try:
        # Throttle: block here if 2 different parses are already in progress.
        logger.info("Cache MISS %s — waiting for parse slot...", key)
        with _PARSE_SEMAPHORE:
            logger.info("Parsing PBF for %s...", key)
            left, bottom, right, top = bbox
            osm = OSM(pbf_path, bounding_box=[left, bottom, right, top])

            # Submit the three independent extractions to _PBF_EXECUTOR.
            future_graph:     Future[nx.MultiDiGraph]  = _PBF_EXECUTOR.submit(_extract_graph, osm)
            future_amenities: Future[gpd.GeoDataFrame] = _PBF_EXECUTOR.submit(_extract_amenities, osm, amenity)
            future_buildings: Future[gpd.GeoDataFrame] = _PBF_EXECUTOR.submit(_extract_residential, osm)

            graph           = future_graph.result()
            amenities_gdf   = future_amenities.result()
            residential_gdf = future_buildings.result()

            result: dict[str, Any] = {
                "graph":           graph,
                "amenities_gdf":   amenities_gdf,
                "residential_gdf": residential_gdf,
            }

            with _CACHE_LOCK:
                _evict_lru()
                _CACHE[key] = result
                logger.info("Cached key=%s  (total cached: %d)", key, len(_CACHE))

        return result, False

    finally:
        # Always clean up the event and wake up any waiting threads, even on error
        with _CACHE_LOCK:
            if key in _IN_PROGRESS:
                del _IN_PROGRESS[key]
        event.set()


# ---------------------------------------------------------------------------
# Public async API
# ---------------------------------------------------------------------------


async def fetch_osm_data(
    bbox: tuple[float, float, float, float],
    amenity: str,
) -> tuple[dict[str, Any], bool]:
    """Async entry point — parse (or cache-hit) the local PBF for the given bbox.

    Returns:
        (osm_data, cached) — osm_data contains graph/amenities/residential;
        cached is True when the result was served from the in-process cache.

    Runs _extract_all_sync in _PARSE_ORCHESTRATOR (not _PBF_EXECUTOR) so the
    orchestrator never consumes sub-task slots, preventing thread starvation.
    """
    min_lon = bbox[0]
    if min_lon < 0:
        pbf_path = "data/london-0.6,51.293_0.423,51.685.osm.pbf"
    elif min_lon >= 3 and min_lon < 5:
        pbf_path = "data/lagos.pbf"
    elif min_lon >= 5 and min_lon < 7:
        pbf_path = "data/edostate_4.84,6.043_6.884,7.295.osm.pbf"
    elif min_lon >= 7:
        pbf_path = "data/abuja_7.234,8.909_7.745,9.22.osm.pbf"
    else:
        pbf_path = os.getenv("PBF_FILE_PATH", "data/edostate_4.84,6.043_6.884,7.295.osm.pbf")

    if not os.path.exists(pbf_path):
        logger.error("PBF file not found: %s", pbf_path)
        raise FileNotFoundError(f"Missing OSM data file: {pbf_path}")

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        _PARSE_ORCHESTRATOR,
        partial(_extract_all_sync, bbox, amenity, pbf_path),
    )


def get_cache_info() -> dict[str, Any]:
    """Return the current cache state for the /cache-info debug endpoint."""
    with _CACHE_LOCK:
        entries = []
        for key in _CACHE:
            # key is a tuple: (minLon, minLat, maxLon, maxLat, amenity)
            bbox_part = key[:4]
            amenity_part = key[4] if len(key) > 4 else "unknown"
            entries.append({
                "bbox": list(bbox_part),
                "amenity": amenity_part,
            })
        return {
            "entries":     len(_CACHE),
            "max_entries": _CACHE_MAX,
            "keys":        entries,
        }
