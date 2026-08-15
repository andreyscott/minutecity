"""
Accessibility Service
=====================
Computes 15-minute walking isochrones from a NetworkX graph and calculates
what percentage of residential buildings fall within walking distance of
the queried amenity type.

Performance optimizations:
  - KDTree bulk query: all amenity centroids are looked up in a single
    vectorised call instead of one-at-a-time, removing the Python loop overhead.
  - Vectorised geom_type filter: uses ``gdf.geom_type == "Point"`` instead of
    a Python ``apply`` lambda — purely C-level pandas operation.
  - itertuples instead of iterrows: 5–10× faster for large DataFrames.
  - Vectorised coverage check: uses GeoDataFrame.sjoin (spatial join) instead
    of a Python lambda loop — O(n log n) instead of O(n).
  - GeoJSON serialisation: calls shapely.geometry.mapping directly, avoiding
    intermediate GeoDataFrame allocation.
"""

import asyncio
import logging
from functools import partial
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from scipy.spatial import KDTree
from shapely.geometry import MultiPoint, MultiPolygon, Point, Polygon, mapping
from shapely.ops import unary_union

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _walk_distance_m(speed_kmh: float, minutes: int) -> float:
    """Walking distance in metres for a given speed and time budget."""
    return (speed_kmh * 1000 / 60) * minutes


def _geometry_to_geojson(geom) -> dict:
    """Shapely geometry → GeoJSON geometry dict via shapely.mapping (fast path)."""
    return dict(mapping(geom))


# ---------------------------------------------------------------------------
# KDTree helpers
# ---------------------------------------------------------------------------


def _build_kdtree(graph: nx.MultiDiGraph) -> tuple[list, KDTree | None]:
    """Build a KDTree from graph node (x, y) positions.

    Returns:
        (node_ids, kd_tree) — kd_tree is None when the graph has no nodes.
    """
    node_ids = list(graph.nodes)
    if not node_ids:
        return node_ids, None
    coords = np.array([(graph.nodes[n]["x"], graph.nodes[n]["y"]) for n in node_ids])
    return node_ids, KDTree(coords)


# ---------------------------------------------------------------------------
# Isochrone computation
# ---------------------------------------------------------------------------


def _isochrone_polygon(G: Any, center_node: int, walk_dist_m: float) -> Polygon | None:
    """Compute the convex hull of all nodes reachable within *walk_dist_m* metres
    from *center_node* along network edges.

    Returns None when fewer than 3 nodes are reachable (degenerate hull) or when
    the hull degenerates to a LineString/Point (e.g. colinear nodes).
    """
    try:
        sub = nx.ego_graph(G, center_node, radius=walk_dist_m, distance="length")
        if len(sub.nodes) < 3:
            return None
        node_data = np.array([(d["x"], d["y"]) for _, d in sub.nodes(data=True)])
        hull = MultiPoint(node_data).convex_hull
        # convex_hull of colinear points returns a LineString, not a Polygon
        if not isinstance(hull, Polygon):
            return None
        return hull
    except Exception as exc:
        logger.debug("Isochrone failed for node %s: %s", center_node, exc)
        return None


# ---------------------------------------------------------------------------
# Core synchronous computation
# ---------------------------------------------------------------------------


def _compute_accessibility_sync(
    graph: Any,
    amenities_gdf: gpd.GeoDataFrame,
    residential_gdf: gpd.GeoDataFrame,
    walking_speed_kmh: float,
    walk_minutes: int,
    bbox: tuple[float, float, float, float],
) -> dict[str, Any]:
    """Compute isochrones and residential coverage (runs in a thread-pool executor).

    Steps:
      1. Build a KDTree of graph nodes.
      2. Vectorised geom_type filter — no Python ``apply`` overhead.
      3. Bulk-query the nearest node for every amenity in one vectorised call.
      4. Compute isochrone polygons for each amenity and merge them.
      5. Use GeoDataFrame.sjoin to vectorise the containment check — far faster
         than a per-centroid Python loop.

    Returns a dict with coverage stats and GeoJSON FeatureCollections.
    """
    walk_dist_m = _walk_distance_m(walking_speed_kmh, walk_minutes)
    logger.info(
        "Isochrone pass: dist=%.0fm  amenities=%d  residential=%d",
        walk_dist_m, len(amenities_gdf), len(residential_gdf),
    )

    # ── 1. KDTree build ───────────────────────────────────────────────────────
    node_ids, kd_tree = _build_kdtree(graph)

    # ── 2. Vectorised Point filter ────────────────────────────────────────────
    # geom_type is a pandas Series of strings — comparison is C-level.
    if not amenities_gdf.empty:
        point_mask = amenities_gdf.geometry.geom_type == "Point"
        valid_amenities = amenities_gdf[point_mask].copy()
    else:
        valid_amenities = amenities_gdf

    isochrone_polygons: list[Polygon] = []
    amenity_features: list[dict]      = []

    # ── 3. Nearest-node bulk lookup ──────────────────────────────────────────
    if kd_tree is not None and not valid_amenities.empty:
        coords = np.array([[g.x, g.y] for g in valid_amenities.geometry])
        # Single vectorised query — all amenities at once
        _, nearest_indices = kd_tree.query(coords)
        center_nodes = [node_ids[i] for i in nearest_indices]

        # Pre-check which optional columns exist in the GDF to avoid AttributeError.
        # itertuples renames columns that clash with Python builtins (e.g. 'type' → '_5');
        # we guard every optional field with getattr so missing columns are handled cleanly.
        has_name_col = "name" in valid_amenities.columns

        # itertuples is 5–10× faster than iterrows for large frames
        for row, center_node in zip(valid_amenities.itertuples(index=True), center_nodes):
            idx = row.Index
            pt: Point = row.geometry
            try:
                poly = _isochrone_polygon(graph, center_node, walk_dist_m)
                if poly is not None and not poly.is_empty:
                    isochrone_polygons.append(poly)

                # Amenity GeoJSON feature — extract optional fields safely
                name_val = getattr(row, "name", None) if has_name_col else None
                props: dict[str, Any] = {
                    "amenity_id": str(idx),
                    "name": name_val if (name_val and not (isinstance(name_val, float) and np.isnan(name_val))) else "Unknown",
                }
                for field in ("addr:street", "opening_hours", "phone", "website"):
                    attr = field.replace(":", "_")   # itertuples escapes colons
                    val = getattr(row, attr, None)
                    if val is not None and not (isinstance(val, float) and np.isnan(val)):
                        props[field] = str(val)

                amenity_features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [pt.x, pt.y]},
                    "properties": props,
                })
            except Exception as exc:
                logger.debug("Skipping amenity %s: %s", idx, exc)

    # ── 4. Merge isochrones ──────────────────────────────────────────────────
    merged_iso: Polygon | MultiPolygon = (
        unary_union(isochrone_polygons) if isochrone_polygons else Polygon()
    )

    iso_features = [
        {
            "type": "Feature",
            "geometry": _geometry_to_geojson(p),
            "properties": {
                "amenity_index": i,
                "walk_minutes": walk_minutes,
                "walk_distance_m": round(walk_dist_m),
            },
        }
        for i, p in enumerate(isochrone_polygons)
        if p and not p.is_empty
    ]

    # ── 5. Vectorised coverage check (spatial join) ──────────────────────────
    total_residential = len(residential_gdf)
    covered_residential = 0
    residential_features: list[dict] = []

    if total_residential > 0:
        if not merged_iso.is_empty:
            iso_gdf = gpd.GeoDataFrame(geometry=[merged_iso], crs="EPSG:4326")
            centroids_gdf = gpd.GeoDataFrame(
                {"orig_idx": range(total_residential)},
                geometry=residential_gdf["centroid"].values,
                crs="EPSG:4326",
            )
            joined = centroids_gdf.sjoin(iso_gdf, how="left", predicate="within")
            # sjoin can produce duplicate rows when a centroid falls inside multiple
            # isochrone sub-polygons. Drop duplicates keyed on the left-hand index
            # (orig_idx) and reset so the mask aligns positionally with residential_gdf.
            joined_deduped = joined[~joined.index.duplicated(keep="first")]
            covered_mask: pd.Series = ~joined_deduped["index_right"].isna()
            covered_mask = covered_mask.reset_index(drop=True)
            covered_residential = int(covered_mask.sum())
        else:
            covered_mask = pd.Series([False] * total_residential)

        # itertuples is faster than iterrows for building the GeoJSON output
        for i, row in enumerate(residential_gdf.itertuples(index=False)):
            is_covered = bool(covered_mask.iloc[i])
            centroid = row.centroid if row.centroid is not None else row.geometry.centroid
            try:
                geom_json = _geometry_to_geojson(row.geometry)
            except Exception:
                geom_json = {"type": "Point", "coordinates": [centroid.x, centroid.y]}

            building_val = getattr(row, "building", None) or "residential"
            residential_features.append({
                "type": "Feature",
                "geometry": geom_json,
                "properties": {
                    "covered": is_covered,
                    "building": building_val,
                },
            })

    coverage_pct = (
        covered_residential / total_residential * 100 if total_residential > 0 else 0.0
    )

    return {
        "coverage_pct":        round(coverage_pct, 2),
        "total_residential":   total_residential,
        "covered_residential": covered_residential,
        "amenity_count":       len(amenity_features),
        "isochrone_geojson":   {"type": "FeatureCollection", "features": iso_features},
        "amenity_geojson":     {"type": "FeatureCollection", "features": amenity_features},
        "residential_geojson": {"type": "FeatureCollection", "features": residential_features},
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
    """Async wrapper — offloads CPU-bound work to the default thread-pool executor."""
    loop = asyncio.get_running_loop()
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
