"""
Accessibility Service
=====================
Computes walking isochrones from a street network and calculates what
percentage of residential buildings fall within walking distance of the
queried amenity type.

How it works
------------
1. The street network is held as a :class:`WalkNetwork` — a SciPy CSR
   adjacency matrix (edge lengths in metres) plus a KD-tree over node
   coordinates. It is built once per area and cached by ``osm_service``.
2. Every amenity is snapped to its nearest network node (one vectorised
   KD-tree query). Amenities that snap to the same node share one isochrone.
3. ``scipy.sparse.csgraph.dijkstra`` computes walking distances from all
   amenity nodes at once (in C, bounded by the walk distance), replacing one
   pure-Python ``networkx.ego_graph`` call per amenity.
4. Each isochrone is the convex hull of the nodes reachable within the walk
   distance. A residential building is "covered" when its centroid lies in
   the union of the isochrones (vectorised ``shapely.contains_xy``).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from functools import partial
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import KDTree
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

# 6 decimal places of a degree is ~0.1 m — far below what a map can show, and
# it cuts the GeoJSON payload by roughly a third versus full float precision.
COORD_DECIMALS = 6

# Upper bound on the number of cells in one Dijkstra distance block
# (rows = sources, cols = nodes). 4M float64 cells ≈ 32 MB.
_DIJKSTRA_CELL_BUDGET = 4_000_000

# Edges with zero length would be dropped by the sparse matrix, disconnecting
# the graph; give them a negligible positive weight instead.
_MIN_EDGE_LENGTH_M = 1e-6


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _walk_distance_m(speed_kmh: float, minutes: int) -> float:
    """Walking distance in metres for a given speed and time budget."""
    return (speed_kmh * 1000 / 60) * minutes


def _geometry_to_geojson(geom) -> dict:
    """Shapely geometry → GeoJSON geometry dict."""
    return dict(mapping(geom))


def _round_coords(geoms: np.ndarray) -> np.ndarray:
    """Round every coordinate of an array of geometries (vectorised)."""
    return shapely.transform(geoms, lambda c: np.round(c, COORD_DECIMALS))


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and np.isnan(value))


# ---------------------------------------------------------------------------
# Walk network (sparse-matrix representation of the street graph)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WalkNetwork:
    """Street network prepared for fast shortest-path queries.

    Attributes:
        node_ids:  Original graph node ids; position ``i`` ↔ matrix index ``i``.
        coords:    ``(n, 2)`` array of node ``(lon, lat)``.
        adjacency: ``(n, n)`` CSR matrix of edge lengths in metres. When the
                   source graph has parallel edges, the shortest is kept.
        kdtree:    KD-tree over ``coords`` (``None`` for an empty network).
    """

    node_ids: np.ndarray
    coords: np.ndarray
    adjacency: csr_matrix
    kdtree: KDTree | None

    @property
    def n_nodes(self) -> int:
        return len(self.node_ids)

    @classmethod
    def empty(cls) -> "WalkNetwork":
        return cls(np.array([]), np.empty((0, 2)), csr_matrix((0, 0)), None)

    @classmethod
    def from_arrays(
        cls,
        node_ids: np.ndarray,
        coords: np.ndarray,
        src: np.ndarray,
        dst: np.ndarray,
        lengths: np.ndarray,
    ) -> "WalkNetwork":
        """Build from node arrays and edges given as *positional* indices."""
        n = len(node_ids)
        if n == 0:
            return cls.empty()

        src = np.asarray(src, dtype=np.int64)
        dst = np.asarray(dst, dtype=np.int64)
        lengths = np.maximum(np.asarray(lengths, dtype=float), _MIN_EDGE_LENGTH_M)

        # A CSR constructor *sums* duplicate (row, col) entries, so collapse
        # parallel edges to their minimum length first.
        if len(src):
            order = np.lexsort((lengths, dst, src))
            src, dst, lengths = src[order], dst[order], lengths[order]
            first = np.ones(len(src), dtype=bool)
            first[1:] = (src[1:] != src[:-1]) | (dst[1:] != dst[:-1])
            src, dst, lengths = src[first], dst[first], lengths[first]

        adjacency = csr_matrix((lengths, (src, dst)), shape=(n, n))
        coords = np.asarray(coords, dtype=float).reshape(n, 2)
        return cls(np.asarray(node_ids), coords, adjacency, KDTree(coords))

    @classmethod
    def from_graph(cls, graph: nx.MultiDiGraph) -> "WalkNetwork":
        """Build from a NetworkX graph whose nodes carry ``x``/``y`` and whose
        edges carry ``length`` (metres). Missing lengths default to 1, matching
        NetworkX's own weight default."""
        node_ids = list(graph.nodes)
        if not node_ids:
            return cls.empty()
        index = {nid: i for i, nid in enumerate(node_ids)}
        coords = np.array(
            [(graph.nodes[nid]["x"], graph.nodes[nid]["y"]) for nid in node_ids],
            dtype=float,
        )
        edges = [
            (index[u], index[v], 1.0 if length is None else float(length))
            for u, v, length in graph.edges(data="length")
        ]
        if edges:
            src, dst, lengths = (np.array(col) for col in zip(*edges))
        else:
            src = dst = np.array([], dtype=np.int64)
            lengths = np.array([], dtype=float)
        return cls.from_arrays(np.array(node_ids, dtype=object), coords, src, dst, lengths)

    def index_of(self, node_id: Any) -> int | None:
        matches = np.flatnonzero(self.node_ids == node_id)
        return int(matches[0]) if len(matches) else None

    def nearest_nodes(self, xy: np.ndarray) -> np.ndarray:
        """Positional index of the nearest network node for each ``(x, y)`` row."""
        if self.kdtree is None or len(xy) == 0:
            return np.array([], dtype=np.int64)
        _, idx = self.kdtree.query(xy)
        return np.asarray(idx, dtype=np.int64)


def _as_network(graph: Any) -> WalkNetwork:
    return graph if isinstance(graph, WalkNetwork) else WalkNetwork.from_graph(graph)


# ---------------------------------------------------------------------------
# Isochrone computation
# ---------------------------------------------------------------------------


def _hull_of(coords: np.ndarray) -> Polygon | None:
    """Convex hull of a point set, or None when it is degenerate (<3 points,
    or colinear points whose hull is a LineString/Point)."""
    if len(coords) < 3:
        return None
    hull = shapely.convex_hull(shapely.multipoints(coords))
    return hull if isinstance(hull, Polygon) and not hull.is_empty else None


def _isochrones_for_sources(
    net: WalkNetwork, sources: np.ndarray, walk_dist_m: float
) -> list[Polygon | None]:
    """Isochrone polygon for each source node index (same order as *sources*).

    Runs a bounded multi-source Dijkstra in blocks so the dense distance
    matrix never exceeds ``_DIJKSTRA_CELL_BUDGET`` cells.
    """
    if len(sources) == 0 or net.n_nodes == 0:
        return [None] * len(sources)

    block = max(1, _DIJKSTRA_CELL_BUDGET // net.n_nodes)
    polygons: list[Polygon | None] = []
    for start in range(0, len(sources), block):
        chunk = sources[start:start + block]
        dist = dijkstra(net.adjacency, directed=True, indices=chunk, limit=walk_dist_m)
        dist = np.atleast_2d(dist)
        for row in dist:
            polygons.append(_hull_of(net.coords[np.isfinite(row)]))
    return polygons


def _isochrone_polygon(G: Any, center_node: Any, walk_dist_m: float) -> Polygon | None:
    """Isochrone for a single graph node (kept for callers/tests that work on
    a NetworkX graph). Returns None when the hull is degenerate."""
    try:
        net = _as_network(G)
        idx = net.index_of(center_node)
        if idx is None:
            return None
        return _isochrones_for_sources(net, np.array([idx]), walk_dist_m)[0]
    except Exception as exc:  # pragma: no cover — defensive
        logger.debug("Isochrone failed for node %s: %s", center_node, exc)
        return None


# ---------------------------------------------------------------------------
# GeoJSON builders
# ---------------------------------------------------------------------------


_OPTIONAL_AMENITY_FIELDS = ("addr:street", "opening_hours", "phone", "website")


def _amenity_features(amenities: gpd.GeoDataFrame) -> list[dict]:
    names = amenities["name"] if "name" in amenities.columns else pd.Series(
        [None] * len(amenities), index=amenities.index
    )
    optional = {
        field: amenities[field]
        for field in _OPTIONAL_AMENITY_FIELDS
        if field in amenities.columns
    }
    xs = np.round(amenities.geometry.x.to_numpy(), COORD_DECIMALS)
    ys = np.round(amenities.geometry.y.to_numpy(), COORD_DECIMALS)

    features = []
    for pos, idx in enumerate(amenities.index):
        name = names.iloc[pos]
        props: dict[str, Any] = {
            "amenity_id": str(idx),
            "name": "Unknown" if _is_missing(name) or name == "" else str(name),
        }
        for field, column in optional.items():
            value = column.iloc[pos]
            if not _is_missing(value):
                props[field] = str(value)
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(xs[pos]), float(ys[pos])]},
            "properties": props,
        })
    return features


def _residential_features(
    residential: gpd.GeoDataFrame, covered: np.ndarray
) -> list[dict]:
    geoms = _round_coords(residential.geometry.to_numpy())
    if "building" in residential.columns:
        kinds = residential["building"].to_numpy()
    else:
        kinds = np.full(len(residential), None)

    features = []
    for geom, kind, is_covered in zip(geoms, kinds, covered):
        features.append({
            "type": "Feature",
            "geometry": _geometry_to_geojson(geom),
            "properties": {
                "covered": bool(is_covered),
                "building": kind if isinstance(kind, str) and kind else "residential",
            },
        })
    return features


# ---------------------------------------------------------------------------
# Core synchronous computation
# ---------------------------------------------------------------------------


def _centroid_xy(residential: gpd.GeoDataFrame) -> tuple[np.ndarray, np.ndarray]:
    if "centroid" in residential.columns:
        centroids = gpd.GeoSeries(residential["centroid"].to_numpy())
        missing = centroids.isna().to_numpy()
        if missing.any():
            centroids[missing] = residential.geometry[missing].centroid.to_numpy()
    else:
        centroids = residential.geometry.centroid
    return centroids.x.to_numpy(), centroids.y.to_numpy()


def _compute_accessibility_sync(
    graph: Any,
    amenities_gdf: gpd.GeoDataFrame,
    residential_gdf: gpd.GeoDataFrame,
    walking_speed_kmh: float,
    walk_minutes: int,
    bbox: tuple[float, float, float, float],
) -> dict[str, Any]:
    """Compute isochrones and residential coverage (runs in a thread-pool executor).

    ``graph`` may be a prepared :class:`WalkNetwork` (the fast path used in
    production) or a NetworkX graph, which is converted on the fly.

    Returns a dict with coverage stats and GeoJSON FeatureCollections.
    """
    walk_dist_m = _walk_distance_m(walking_speed_kmh, walk_minutes)
    net = _as_network(graph)
    logger.info(
        "Isochrone pass: dist=%.0fm  nodes=%d  amenities=%d  residential=%d",
        walk_dist_m, net.n_nodes, len(amenities_gdf), len(residential_gdf),
    )

    # ── 1. Point amenities only ───────────────────────────────────────────────
    if amenities_gdf.empty:
        amenities = amenities_gdf
    else:
        amenities = amenities_gdf[amenities_gdf.geometry.geom_type == "Point"]

    # ── 2. Snap amenities to the network, one isochrone per distinct node ─────
    isochrone_polygons: list[Polygon] = []
    iso_owner: list[int] = []  # positional index of the first amenity per isochrone
    if net.n_nodes and not amenities.empty:
        xy = np.column_stack([amenities.geometry.x, amenities.geometry.y])
        nearest = net.nearest_nodes(xy)
        sources, first_amenity = np.unique(nearest, return_index=True)
        for poly, owner in zip(
            _isochrones_for_sources(net, sources, walk_dist_m), first_amenity
        ):
            if poly is not None:
                isochrone_polygons.append(poly)
                iso_owner.append(int(owner))

    amenity_features = _amenity_features(amenities) if not amenities.empty else []

    # ── 3. Merge isochrones and test residential coverage ─────────────────────
    merged_iso: Polygon | MultiPolygon = (
        unary_union(isochrone_polygons) if isochrone_polygons else Polygon()
    )

    total_residential = len(residential_gdf)
    if total_residential and not merged_iso.is_empty:
        shapely.prepare(merged_iso)
        cx, cy = _centroid_xy(residential_gdf)
        covered = shapely.contains_xy(merged_iso, cx, cy)
    else:
        covered = np.zeros(total_residential, dtype=bool)
    covered_residential = int(covered.sum())

    iso_geoms = _round_coords(np.array(isochrone_polygons, dtype=object))
    iso_features = [
        {
            "type": "Feature",
            "geometry": _geometry_to_geojson(poly),
            "properties": {
                "amenity_index": owner,
                "walk_minutes": walk_minutes,
                "walk_distance_m": round(walk_dist_m),
            },
        }
        for poly, owner in zip(iso_geoms, iso_owner)
    ]

    residential_features = (
        _residential_features(residential_gdf, covered) if total_residential else []
    )

    coverage_pct = covered_residential / total_residential * 100 if total_residential else 0.0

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
