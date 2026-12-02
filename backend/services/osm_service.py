"""
OSM Data Service
================
Reads local ``.osm.pbf`` extracts with pyrosm and turns them into the three
inputs the accessibility analysis needs: a walking network, amenity POIs and
residential buildings. No live network calls are made.

Where the data comes from
-------------------------
Every ``*.pbf`` file in ``OSM_DATA_DIR`` (default ``data/``) is a *region*.
Its coverage comes from the bounding box in the PBF header (or, failing that,
from a ``name_minLon,minLat_maxLon,maxLat.osm.pbf`` file name). A request is
served from the smallest region that covers it, so adding a city is as simple
as dropping a Geofabrik / BBBike extract into ``data/``.

Why it is fast (after the first time)
-------------------------------------
Parsing a PBF is by far the slowest step (~60 s for the Lagos preset), so the
service avoids doing it whenever it can:

* **Amenity-independent cache.** One parse extracts the walking network, the
  residential buildings *and* the POIs for every supported amenity type.
  Switching from "hospital" to "school" is then a cache hit, not a re-parse.
* **Grid-snapped keys.** Request bboxes are snapped outward to a 0.01° grid,
  so nearby requests share one cached area; results are clipped back to the
  exact requested bbox.
* **Two cache tiers.** An in-memory LRU, backed by a disk cache in
  ``OSM_CACHE_DIR`` that survives restarts and redeploys (mount it as a
  volume). The disk entry is keyed on the PBF's size and mtime, so replacing a
  data file invalidates it automatically.
* **Single-flight parsing.** Concurrent requests for the same area await one
  shared parse instead of starting duplicates.
"""

from __future__ import annotations

import asyncio
import glob
import logging
import math
import os
import pickle
import re
import warnings
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from services.accessibility import WalkNetwork

logger = logging.getLogger(__name__)

BBox = tuple[float, float, float, float]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

OSM_DATA_DIR = os.getenv("OSM_DATA_DIR", "data")
OSM_CACHE_DIR = os.getenv("OSM_CACHE_DIR", "cache")
DISK_CACHE_ENABLED = os.getenv("OSM_DISK_CACHE", "1") not in ("0", "false", "False")
_CACHE_MAX = int(os.getenv("OSM_CACHE_MAX_AREAS", "8"))
_MAX_CONCURRENT_PARSES = int(os.getenv("OSM_MAX_CONCURRENT_PARSES", "1"))

# Bump when the shape of a cached area changes, to invalidate old disk entries.
_CACHE_FORMAT_VERSION = 2

_GRID = 100  # snap bboxes outward to a 1/100° (~1.1 km) grid

# ---------------------------------------------------------------------------
# Tag definitions
# ---------------------------------------------------------------------------

AMENITY_TAGS: dict[str, dict[str, list[str]]] = {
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


def _combined_poi_filter() -> dict[str, list[str]]:
    """One pyrosm filter matching every supported amenity type."""
    combined: dict[str, list[str]] = {}
    for tags in AMENITY_TAGS.values():
        for key, values in tags.items():
            combined.setdefault(key, [])
            combined[key].extend(v for v in values if v not in combined[key])
    return combined


# ---------------------------------------------------------------------------
# Regions (which PBF file covers which area)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Region:
    name: str
    pbf_path: str
    bounds: BBox  # minLon, minLat, maxLon, maxLat

    @property
    def area(self) -> float:
        return (self.bounds[2] - self.bounds[0]) * (self.bounds[3] - self.bounds[1])

    def contains(self, bbox: BBox) -> bool:
        b = self.bounds
        return b[0] <= bbox[0] and b[1] <= bbox[1] and bbox[2] <= b[2] and bbox[3] <= b[3]

    def contains_point(self, lon: float, lat: float) -> bool:
        b = self.bounds
        return b[0] <= lon <= b[2] and b[1] <= lat <= b[3]


_BBOX_IN_NAME = re.compile(
    r"_(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)"
)


def _region_name(path: str) -> str:
    base = os.path.basename(path)
    base = re.sub(r"(\.osm)?\.pbf$", "", base)
    return _BBOX_IN_NAME.sub("", base) or base


def _pbf_bounds(path: str) -> BBox | None:
    """Bounds from the PBF header, falling back to the file name."""
    try:
        from pyrosm.utils import get_bounding_box

        header_bbox = get_bounding_box(path)
        if header_bbox is not None and not header_bbox.is_empty:
            return tuple(float(v) for v in header_bbox.bounds)  # type: ignore[return-value]
    except Exception as exc:  # pragma: no cover — depends on file contents
        logger.debug("Could not read PBF header bounds for %s: %s", path, exc)

    m = _BBOX_IN_NAME.search(os.path.basename(path))
    if m:
        return tuple(float(v) for v in m.groups())  # type: ignore[return-value]
    return None


_REGIONS: list[Region] | None = None


def discover_regions(data_dir: str = OSM_DATA_DIR) -> list[Region]:
    """Scan *data_dir* for PBF files and work out what each one covers."""
    regions = []
    for path in sorted(glob.glob(os.path.join(data_dir, "*.pbf"))):
        bounds = _pbf_bounds(path)
        if bounds is None:
            logger.warning("Skipping %s: cannot determine its coverage bbox", path)
            continue
        regions.append(Region(_region_name(path), path, bounds))
        logger.info("Region %-10s %s  bounds=%s", regions[-1].name, path, bounds)
    return regions


def get_regions() -> list[Region]:
    global _REGIONS
    if _REGIONS is None:
        _REGIONS = discover_regions()
    return _REGIONS


class RegionNotCoveredError(LookupError):
    """No local PBF file covers the requested bounding box."""


def resolve_region(bbox: BBox) -> Region:
    """Pick the smallest region that covers *bbox* (or, failing that, its centre)."""
    regions = get_regions()
    covering = [r for r in regions if r.contains(bbox)]
    if not covering:
        cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
        covering = [r for r in regions if r.contains_point(cx, cy)]
    if covering:
        return min(covering, key=lambda r: r.area)

    # Legacy single-file setup: PBF_FILE_PATH pointing outside OSM_DATA_DIR.
    fallback = os.getenv("PBF_FILE_PATH")
    if fallback and os.path.exists(fallback) and not regions:
        bounds = _pbf_bounds(fallback) or (-180.0, -90.0, 180.0, 90.0)
        return Region(_region_name(fallback), fallback, bounds)

    available = ", ".join(r.name for r in regions) or "none"
    raise RegionNotCoveredError(
        "No OpenStreetMap data is loaded for this area. "
        f"Available regions: {available}."
    )


# ---------------------------------------------------------------------------
# Cache keys
# ---------------------------------------------------------------------------


def _snap_bbox(bbox: BBox) -> BBox:
    """Expand *bbox* outward to the enclosing 1/_GRID° grid cells.

    Rounding to 9 d.p. first stops float noise (3.35 * 100 = 334.99999…)
    from pushing a value into the neighbouring cell.
    """
    min_lon, min_lat, max_lon, max_lat = bbox
    down = lambda v: math.floor(round(v * _GRID, 9)) / _GRID  # noqa: E731
    up = lambda v: math.ceil(round(v * _GRID, 9)) / _GRID  # noqa: E731
    return (down(min_lon), down(min_lat), up(max_lon), up(max_lat))


def _cache_key(bbox: BBox) -> BBox:
    """Areas are cached per snapped bbox — independent of the amenity type."""
    return _snap_bbox(bbox)


# ---------------------------------------------------------------------------
# Cached area
# ---------------------------------------------------------------------------


@dataclass
class AreaData:
    """Everything parsed from the PBF for one snapped bbox."""

    region: str
    bbox: BBox
    network: WalkNetwork
    pois_gdf: gpd.GeoDataFrame         # all supported amenity types, as points
    residential_gdf: gpd.GeoDataFrame  # polygons + a 'centroid' column

    def amenities(self, amenity: str, bbox: BBox) -> gpd.GeoDataFrame:
        pois = self.pois_gdf
        if pois.empty:
            return pois
        mask = np.zeros(len(pois), dtype=bool)
        for key, values in AMENITY_TAGS.get(amenity, {}).items():
            if key in pois.columns:
                mask |= pois[key].isin(values).to_numpy()
        selected = pois[mask]
        inside = _points_in_bbox(selected.geometry.x, selected.geometry.y, bbox)
        return selected[inside].reset_index(drop=True)

    def residential(self, bbox: BBox) -> gpd.GeoDataFrame:
        res = self.residential_gdf
        if res.empty:
            return res
        centroids = gpd.GeoSeries(res["centroid"].to_numpy())
        inside = _points_in_bbox(centroids.x.to_numpy(), centroids.y.to_numpy(), bbox)
        return res[inside].reset_index(drop=True)


def _points_in_bbox(xs, ys, bbox: BBox) -> np.ndarray:
    xs, ys = np.asarray(xs), np.asarray(ys)
    return (xs >= bbox[0]) & (xs <= bbox[2]) & (ys >= bbox[1]) & (ys <= bbox[3])


def _empty_gdf() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))


# ---------------------------------------------------------------------------
# PBF extraction (synchronous — runs in a worker thread)
# ---------------------------------------------------------------------------


def _open_pbf(pbf_path: str, bbox: BBox):
    # pyrosm's default in-memory reader decodes the file once and reuses it for
    # every get_* call. (Its multi-process "out_of_core" engine re-reads the
    # file per call and benchmarked slower here: ~72 s vs ~61 s for Lagos.)
    from pyrosm import OSM

    return OSM(pbf_path, bounding_box=list(bbox))


def _extract_network(osm) -> WalkNetwork:
    nodes, edges = osm.get_network(network_type="walking", nodes=True)
    if nodes is None or edges is None or len(edges) == 0:
        logger.warning("No walking network found in bounding box.")
        return WalkNetwork.empty()
    graph = osm.to_graph(nodes, edges, graph_type="networkx", network_type="walking")
    network = WalkNetwork.from_graph(graph)
    logger.info("Walk network: %d nodes, %d edges", network.n_nodes, network.adjacency.nnz)
    return network


def _centroids(geoms: gpd.GeoSeries) -> gpd.GeoSeries:
    # Centroids in lon/lat are slightly off for large polygons, but buildings
    # and POIs are tiny, so the error is centimetres — silence the CRS warning.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*geographic CRS.*")
        return geoms.centroid


def _to_points(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    gdf = gdf[gdf.geometry.geom_type.isin(["Point", "Polygon", "MultiPolygon"])]
    is_point = (gdf.geometry.geom_type == "Point").to_numpy()
    points = gdf.geometry.copy()
    points[~is_point] = _centroids(gdf.geometry[~is_point])
    return gdf.set_geometry(points).reset_index(drop=True)


def _extract_pois(osm) -> gpd.GeoDataFrame:
    pois = osm.get_pois(custom_filter=_combined_poi_filter())
    if pois is None or pois.empty:
        logger.warning("No amenity POIs found in bounding box.")
        return _empty_gdf()
    pois = _to_points(pois)
    logger.info("POIs (all amenity types): %d features", len(pois))
    return pois


def _extract_residential(osm) -> gpd.GeoDataFrame:
    buildings = osm.get_buildings(custom_filter=RESIDENTIAL_TAGS)
    if buildings is None or buildings.empty:
        logger.warning("No residential buildings found.")
        return _empty_gdf()
    gdf = buildings[buildings.geometry.geom_type.isin(["Polygon", "MultiPolygon", "Point"])]
    keep = [c for c in ("building", "geometry") if c in gdf.columns]
    gdf = gdf[keep].reset_index(drop=True)
    gdf["centroid"] = _centroids(gdf.geometry).to_numpy()
    logger.info("Residential buildings: %d features", len(gdf))
    return gdf


def _parse_area(region: Region, snapped: BBox) -> AreaData:
    """Parse one snapped bbox out of the region's PBF.

    The three extractions run *sequentially on one OSM object*: pyrosm reads
    and decodes the PBF on the first call and reuses the decoded elements for
    the next two. (Running them in parallel threads made each thread decode
    the whole file itself, tripling the work.)
    """
    logger.info("Parsing %s for bbox=%s …", region.pbf_path, snapped)
    osm = _open_pbf(region.pbf_path, snapped)
    network = _extract_network(osm)
    pois = _extract_pois(osm)
    residential = _extract_residential(osm)
    return AreaData(region.name, snapped, network, pois, residential)


# ---------------------------------------------------------------------------
# Disk cache
# ---------------------------------------------------------------------------


def _disk_path(region: Region, snapped: BBox) -> str:
    stat = os.stat(region.pbf_path)
    fingerprint = f"{stat.st_size}-{int(stat.st_mtime)}"
    bbox_part = "_".join(f"{v:.2f}" for v in snapped)
    name = f"v{_CACHE_FORMAT_VERSION}_{region.name}_{bbox_part}_{fingerprint}.pkl"
    return os.path.join(OSM_CACHE_DIR, name)


def _load_from_disk(path: str) -> AreaData | None:
    if not (DISK_CACHE_ENABLED and os.path.exists(path)):
        return None
    try:
        # Only files this service wrote itself are ever read from OSM_CACHE_DIR.
        with open(path, "rb") as fh:
            area = pickle.load(fh)
        logger.info("Disk cache HIT %s", os.path.basename(path))
        return area
    except Exception as exc:
        logger.warning("Ignoring unreadable cache file %s: %s", path, exc)
        return None


def _save_to_disk(path: str, area: AreaData) -> None:
    if not DISK_CACHE_ENABLED:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.tmp-{os.getpid()}"
        with open(tmp, "wb") as fh:
            pickle.dump(area, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)  # atomic: readers never see a half-written file
        logger.info("Disk cache WRITE %s", os.path.basename(path))
    except Exception as exc:
        logger.warning("Could not write cache file %s: %s", path, exc)


def _load_or_parse(region: Region, snapped: BBox) -> tuple[AreaData, bool]:
    """Return (area, from_disk)."""
    path = _disk_path(region, snapped)
    area = _load_from_disk(path)
    if area is not None:
        return area, True
    area = _parse_area(region, snapped)
    _save_to_disk(path, area)
    return area, False


# ---------------------------------------------------------------------------
# In-memory LRU + single-flight (all bookkeeping happens on the event loop)
# ---------------------------------------------------------------------------

_CACHE: OrderedDict[tuple, AreaData] = OrderedDict()
_IN_FLIGHT: dict[tuple, asyncio.Future] = {}
_PARSE_EXECUTOR = ThreadPoolExecutor(
    max_workers=max(1, _MAX_CONCURRENT_PARSES), thread_name_prefix="pbf-parse"
)


def _remember(key: tuple, area: AreaData) -> None:
    _CACHE[key] = area
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX:
        evicted, _ = _CACHE.popitem(last=False)
        logger.info("Memory cache evicted (LRU): %s", evicted)


async def get_area(bbox: BBox) -> tuple[AreaData, bool]:
    """Return (area, cached) for the snapped bbox around *bbox*.

    ``cached`` is True when no PBF parse was needed (memory or disk hit).
    """
    region = resolve_region(bbox)
    snapped = _cache_key(bbox)
    key = (region.name, snapped)

    if key in _CACHE:
        _CACHE.move_to_end(key)
        logger.info("Memory cache HIT %s", key)
        return _CACHE[key], True

    # Someone is already loading this area — share their result.
    if key in _IN_FLIGHT:
        logger.info("Awaiting in-flight load for %s", key)
        area = await asyncio.shield(_IN_FLIGHT[key])
        return area, True

    loop = asyncio.get_running_loop()
    future: asyncio.Future = loop.create_future()
    _IN_FLIGHT[key] = future
    try:
        area, from_disk = await loop.run_in_executor(
            _PARSE_EXECUTOR, _load_or_parse, region, snapped
        )
        _remember(key, area)
        future.set_result(area)
        return area, from_disk
    except BaseException as exc:
        future.set_exception(exc)
        future.exception()  # mark retrieved so asyncio doesn't warn when nobody waits
        raise
    finally:
        _IN_FLIGHT.pop(key, None)


# ---------------------------------------------------------------------------
# Public async API
# ---------------------------------------------------------------------------


async def fetch_osm_data(bbox: BBox, amenity: str) -> tuple[dict[str, Any], bool]:
    """Return the analysis inputs for *bbox* / *amenity*.

    Returns:
        (osm_data, cached) — osm_data has ``graph`` (a WalkNetwork),
        ``amenities_gdf`` and ``residential_gdf``, clipped to *bbox*;
        cached is True when no PBF parse was needed.

    Raises:
        RegionNotCoveredError: no local PBF covers the bbox.
    """
    area, cached = await get_area(bbox)
    return {
        "graph": area.network,
        "amenities_gdf": area.amenities(amenity, bbox),
        "residential_gdf": area.residential(bbox),
    }, cached


async def fetch_osm_data_all(bbox: BBox) -> tuple[dict[str, Any], bool]:
    """Like :func:`fetch_osm_data`, but with amenities for every supported type.

    Returns:
        (osm_data, cached) where osm_data has ``graph``, ``residential_gdf`` and
        ``amenities_by_type`` ({amenity: GeoDataFrame}, in AMENITY_TAGS order).
    """
    area, cached = await get_area(bbox)
    return {
        "graph": area.network,
        "amenities_by_type": {a: area.amenities(a, bbox) for a in AMENITY_TAGS},
        "residential_gdf": area.residential(bbox),
    }, cached


async def prewarm(bboxes: list[BBox]) -> None:
    """Load each bbox into the cache (from disk if possible), one at a time."""
    for bbox in bboxes:
        try:
            _, cached = await get_area(bbox)
            logger.info("Pre-warmed %s (%s)", bbox, "cache" if cached else "parsed")
        except Exception as exc:
            logger.warning("Pre-warm failed for %s (non-fatal): %s", bbox, exc)


def get_cache_info() -> dict[str, Any]:
    """Current cache state, for the /cache-info debug endpoint."""
    disk_entries = (
        len(glob.glob(os.path.join(OSM_CACHE_DIR, "*.pkl")))
        if DISK_CACHE_ENABLED and os.path.isdir(OSM_CACHE_DIR)
        else 0
    )
    return {
        "entries": len(_CACHE),
        "max_entries": _CACHE_MAX,
        "keys": [{"region": region, "bbox": list(bbox)} for region, bbox in _CACHE],
        "in_flight": len(_IN_FLIGHT),
        "disk_cache_dir": OSM_CACHE_DIR if DISK_CACHE_ENABLED else None,
        "disk_entries": disk_entries,
    }
