"""
Accessibility Service
=====================
Computes 15-minute walking isochrones from a NetworkX graph extracted
from a local .osm.pbf file, then calculates residential building coverage.
"""

import asyncio
import logging
from functools import partial
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
from scipy.spatial import KDTree
from shapely.geometry import MultiPolygon, Point, Polygon, mapping
from shapely.ops import unary_union

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Distance helpers
# ---------------------------------------------------------------------------


def _meters_from_speed_time(speed_kmh: float, minutes: int) -> float:
    """Convert walking speed and time into a distance in metres."""
    return (speed_kmh * 1000 / 60) * minutes


# ---------------------------------------------------------------------------
# Isochrone computation (synchronous — runs in thread pool)
# ---------------------------------------------------------------------------


def _compute_isochrone_polygon(
    G: Any,
    center_node: int,
    walk_distance_m: float,
) -> Polygon | None:
    """
    Compute a single isochrone polygon for one amenity location.

    Strategy:
    1. Find all nodes within *walk_distance_m* of *center_node* using
       ``nx.ego_graph`` (reachable sub-graph).
    2. Return the convex hull of those node positions.

    Args:
        G: NetworkX street graph with node attributes ``x`` and ``y``.
        center_node: Node ID of the nearest graph node to the amenity.
        walk_distance_m: Maximum walking distance in metres.

    Returns:
        A Shapely ``Polygon`` or ``None`` if there are fewer than 3 reachable nodes.
    """
    try:
        subgraph = nx.ego_graph(
            G,
            center_node,
            radius=walk_distance_m,
            distance="length",
        )
        if len(subgraph.nodes) < 3:
            return None

        node_points = [
            Point(data["x"], data["y"])
            for _, data in subgraph.nodes(data=True)
        ]
        pts_gdf = gpd.GeoDataFrame(geometry=node_points, crs="EPSG:4326")
        return pts_gdf.union_all().convex_hull
    except Exception as exc:
        logger.debug("Isochrone failed for node %d: %s", center_node, exc)
        return None


# ---------------------------------------------------------------------------
# GeoJSON helpers
# ---------------------------------------------------------------------------


def _geometry_to_geojson(geom) -> dict:
    """
    Convert a Shapely geometry to a GeoJSON geometry dict.

    Uses ``shapely.geometry.mapping`` directly — significantly faster than
    round-tripping through ``GeoDataFrame.to_json()``.

    Args:
        geom: Any Shapely geometry.

    Returns:
        A plain ``dict`` conforming to the GeoJSON geometry spec.
    """
    return dict(mapping(geom))


# ---------------------------------------------------------------------------
# Core synchronous accessibility computation
# ---------------------------------------------------------------------------


def _compute_accessibility_sync(
    graph: Any,
    amenities_gdf: gpd.GeoDataFrame,
    residential_gdf: gpd.GeoDataFrame,
    walking_speed_kmh: float,
    walk_minutes: int,
    bbox: tuple[float, float, float, float],
) -> dict[str, Any]:
    """
    Compute isochrones and residential coverage (synchronous).

    Args:
        graph: NetworkX street graph.
        amenities_gdf: GeoDataFrame of amenity point geometries.
        residential_gdf: GeoDataFrame of residential buildings with a ``centroid`` column.
        walking_speed_kmh: Walking speed used to compute the isochrone radius.
        walk_minutes: Walk-time budget in minutes.
        bbox: ``(min_lon, min_lat, max_lon, max_lat)`` — unused here but kept for
              potential future spatial filtering.

    Returns:
        Dict with keys: ``coverage_pct``, ``total_residential``,
        ``covered_residential``, ``amenity_count``, ``isochrone_geojson``,
        ``amenity_geojson``, ``residential_geojson``.
    """
    walk_distance_m = _meters_from_speed_time(walking_speed_kmh, walk_minutes)
    logger.info(
        "Computing isochrones: walk_distance=%.0fm, amenity_count=%d, residential_count=%d",
        walk_distance_m,
        len(amenities_gdf),
        len(residential_gdf),
    )

    # --- Build per-amenity isochrone polygons ---
    isochrone_polygons: list[Polygon] = []
    amenity_features: list[dict] = []

    # Build a KDTree of graph node positions once — O(n log n) upfront,
    # O(log n) per amenity lookup, far cheaper than ox.nearest_nodes per call.
    node_ids = list(graph.nodes)
    if node_ids:
        node_coords = np.array(
            [(graph.nodes[n]["x"], graph.nodes[n]["y"]) for n in node_ids]
        )
        kd_tree = KDTree(node_coords)
    else:
        kd_tree = None

    for idx, row in amenities_gdf.iterrows():
        pt = row.geometry
        if pt is None or not isinstance(pt, Point):
            continue

        try:
            if kd_tree is None:
                continue
            _, nearest_idx = kd_tree.query([pt.x, pt.y])
            center_node = node_ids[nearest_idx]
            poly = _compute_isochrone_polygon(graph, center_node, walk_distance_m)
            if poly is not None and not poly.is_empty:
                isochrone_polygons.append(poly)

            # Build amenity GeoJSON feature
            props: dict[str, Any] = {
                "amenity_id": str(idx),
                "name": row.get("name", "Unknown"),
            }
            for field in ["addr:street", "opening_hours", "phone", "website"]:
                val = row.get(field, None)
                if val is not None and not (isinstance(val, float) and np.isnan(val)):
                    props[field] = str(val)

            amenity_features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [pt.x, pt.y]},
                    "properties": props,
                }
            )
        except Exception as exc:
            logger.debug("Skipping amenity %s: %s", idx, exc)
            continue

    # --- Merge all isochrone polygons into one union ---
    merged_isochrone: Polygon | MultiPolygon = (
        unary_union(isochrone_polygons) if isochrone_polygons else Polygon()
    )

    # --- Build per-amenity isochrone GeoJSON features ---
    iso_features: list[dict] = [
        {
            "type": "Feature",
            "geometry": _geometry_to_geojson(poly),
            "properties": {
                "amenity_index": i,
                "walk_minutes": walk_minutes,
                "walk_distance_m": round(walk_distance_m),
            },
        }
        for i, poly in enumerate(isochrone_polygons)
        if poly and not poly.is_empty
    ]

    # --- Vectorised residential coverage check ---
    total_residential = len(residential_gdf)
    residential_features: list[dict] = []
    covered_residential = 0

    if total_residential > 0:
        if not merged_isochrone.is_empty:
            # Use vectorised GeoSeries.apply for the containment check.
            # Each centroid is tested against the merged isochrone polygon.
            centroids: gpd.GeoSeries = residential_gdf["centroid"].apply(
                lambda c: c if isinstance(c, Point) else c
            )
            covered_mask: list[bool] = centroids.apply(
                lambda c: bool(merged_isochrone.contains(c))
            ).tolist()
            covered_residential = sum(covered_mask)
        else:
            covered_mask = [False] * total_residential

        # Build residential GeoJSON features
        for i, (idx, row) in enumerate(residential_gdf.iterrows()):
            is_covered = covered_mask[i] if not merged_isochrone.is_empty else False
            centroid = row.get("centroid") or row.geometry.centroid
            try:
                geom_json = _geometry_to_geojson(row.geometry)
            except Exception:
                geom_json = {"type": "Point", "coordinates": [centroid.x, centroid.y]}

            residential_features.append(
                {
                    "type": "Feature",
                    "geometry": geom_json,
                    "properties": {
                        "covered": is_covered,
                        "building": row.get("building", "residential"),
                    },
                }
            )

    coverage_pct = (
        (covered_residential / total_residential * 100) if total_residential > 0 else 0.0
    )

    return {
        "coverage_pct": round(coverage_pct, 2),
        "total_residential": total_residential,
        "covered_residential": covered_residential,
        "amenity_count": len(amenity_features),
        "isochrone_geojson": {
            "type": "FeatureCollection",
            "features": iso_features,
        },
        "amenity_geojson": {
            "type": "FeatureCollection",
            "features": amenity_features,
        },
        "residential_geojson": {
            "type": "FeatureCollection",
            "features": residential_features,
        },
    }


# ---------------------------------------------------------------------------
# Async wrapper
# ---------------------------------------------------------------------------


async def compute_accessibility(
    osm_data: dict[str, Any],
    amenity: str,
    walking_speed_kmh: float,
    walk_minutes: int,
    bbox: tuple[float, float, float, float],
) -> dict[str, Any]:
    """
    Async wrapper for the synchronous accessibility computation.

    Offloads CPU-bound work to the default thread-pool executor so the
    FastAPI event loop remains unblocked.

    Args:
        osm_data: Dict returned by :func:`~services.osm_service.fetch_osm_data`.
        amenity: Amenity type key (informational only at this stage).
        walking_speed_kmh: Walking speed in km/h.
        walk_minutes: Walk-time budget in minutes.
        bbox: ``(min_lon, min_lat, max_lon, max_lat)``.

    Returns:
        Result dict from :func:`_compute_accessibility_sync`.
    """
    loop = asyncio.get_running_loop()  # correct API for Python 3.10+
    return await loop.run_in_executor(
        None,
        partial(
            _compute_accessibility_sync,
            osm_data["graph"],
            osm_data["amenities_gdf"],
            osm_data["residential_gdf"],
            walking_speed_kmh,
            walk_minutes,
            bbox,
        ),
    )
