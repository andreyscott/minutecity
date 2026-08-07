"""
Accessibility Service
=====================
Computes 15-minute walking isochrones using OSMnx network analysis,
then calculates the percentage of residential buildings covered.
"""

import asyncio
import json
import logging
from functools import partial
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
import osmnx as ox
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.ops import unary_union

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Isochrone computation (synchronous — runs in thread pool)
# ---------------------------------------------------------------------------


def _meters_from_speed_time(speed_kmh: float, minutes: int) -> float:
    """Convert walking speed + time to distance in metres."""
    return (speed_kmh * 1000 / 60) * minutes


def _compute_isochrone_polygon(
    G: Any,
    center_node: int,
    walk_distance_m: float,
) -> Polygon | None:
    """
    Compute a single isochrone polygon for one amenity location.

    Strategy:
    1. Find all nodes within walk_distance_m of center_node using
       ego_graph (subgraph of reachable nodes).
    2. Extract the convex hull of those node positions.

    Returns None if the node has no reachable neighbours.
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
        return pts_gdf.unary_union.convex_hull
    except Exception as exc:
        logger.debug("Isochrone failed for node %d: %s", center_node, exc)
        return None


def _compute_accessibility_sync(
    graph: Any,
    amenities_gdf: gpd.GeoDataFrame,
    residential_gdf: gpd.GeoDataFrame,
    walking_speed_kmh: float,
    walk_minutes: int,
    bbox: tuple[float, float, float, float],
) -> dict[str, Any]:
    """
    Synchronous accessibility computation.
    """
    walk_distance_m = _meters_from_speed_time(walking_speed_kmh, walk_minutes)
    logger.info(
        "Computing isochrones: walk_distance=%.0fm, amenity_count=%d, residential_count=%d",
        walk_distance_m,
        len(amenities_gdf),
        len(residential_gdf),
    )

    # --- Build isochrone polygons ---
    isochrone_polygons: list[Polygon] = []
    amenity_features: list[dict] = []

    for idx, row in amenities_gdf.iterrows():
        pt = row.geometry
        if pt is None or not isinstance(pt, Point):
            continue

        try:
            # Snap amenity point to nearest graph node
            center_node = ox.nearest_nodes(graph, X=pt.x, Y=pt.y)
            poly = _compute_isochrone_polygon(graph, center_node, walk_distance_m)
            if poly is not None and not poly.is_empty:
                isochrone_polygons.append(poly)

            # Build amenity GeoJSON feature
            props = {
                "amenity_id": str(idx),
                "name": row.get("name", "Unknown"),
            }
            # Safely get common OSM fields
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

    # --- Merge isochrone polygons ---
    if isochrone_polygons:
        merged_isochrone = unary_union(isochrone_polygons)
    else:
        # Fallback: empty polygon
        merged_isochrone = Polygon()

    # --- Build per-amenity isochrone GeoJSON features ---
    iso_features = []
    for i, poly in enumerate(isochrone_polygons):
        if poly and not poly.is_empty:
            iso_features.append(
                {
                    "type": "Feature",
                    "geometry": json.loads(gpd.GeoSeries([poly]).to_json())["features"][0]["geometry"],
                    "properties": {
                        "amenity_index": i,
                        "walk_minutes": walk_minutes,
                        "walk_distance_m": round(walk_distance_m),
                    },
                }
            )

    # --- Coverage analysis ---
    total_residential = len(residential_gdf)
    covered_residential = 0
    residential_features: list[dict] = []

    if total_residential > 0 and not merged_isochrone.is_empty:
        for idx, row in residential_gdf.iterrows():
            centroid = row.get("centroid") or row.geometry.centroid
            is_covered = merged_isochrone.contains(centroid)
            if is_covered:
                covered_residential += 1

            geom = row.geometry
            try:
                geom_json = json.loads(gpd.GeoSeries([geom]).to_json())["features"][0]["geometry"]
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
    Runs in a thread pool to avoid blocking the event loop.
    """
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(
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
    return result
