"""
Unit tests for services/accessibility.py.

All tests are fully offline — they use the mock data from osm_service and
lightweight synthetic graphs, so no real OSM calls are made.
"""

import asyncio
import os

os.environ.setdefault("USE_MOCK_DATA", "1")

import geopandas as gpd
import networkx as nx
import pytest
from shapely.geometry import Point, Polygon

from services.accessibility import (
    _compute_accessibility_sync,
    _isochrone_polygon,
    _geometry_to_geojson,
    _walk_distance_m,
    compute_accessibility,
)


def _generate_mock_data(bbox: tuple[float, float, float, float], amenity: str) -> dict:
    """Generate lightweight synthetic data directly for tests to avoid OSM dependency."""
    left, bottom, right, top = bbox
    mid_lon = (left + right) / 2
    mid_lat = (bottom + top) / 2

    # --- Mock street graph ---
    G = nx.MultiDiGraph()
    G.graph["crs"] = "epsg:4326"
    for node_id, (x, y) in enumerate(
        [(left, bottom), (right, bottom), (left, top), (right, top), (mid_lon, mid_lat)],
        start=1,
    ):
        G.add_node(node_id, x=x, y=y)
    for i in range(1, 5):
        G.add_edge(i, 5, length=400)
        G.add_edge(5, i, length=400)

    # --- Mock amenities ---
    amenities_gdf = gpd.GeoDataFrame(
        {
            "amenity_id": ["mock_1", "mock_2"],
            "name": [f"Mock {amenity.capitalize()} A", f"Mock {amenity.capitalize()} B"],
            "geometry": [
                Point(mid_lon, mid_lat),
                Point(left + (right - left) * 0.25, bottom + (top - bottom) * 0.25),
            ],
        },
        crs="EPSG:4326",
    )

    # --- Mock residential buildings ---
    w = (right - left) * 0.1
    h = (top - bottom) * 0.1
    polygons = [
        Polygon([(left, bottom), (left, bottom + h), (left + w, bottom + h), (left + w, bottom)]),
        Polygon([(right - w, top - h), (right - w, top), (right, top), (right, top - h)]),
        Polygon([
            (mid_lon - w / 2, mid_lat - h / 2),
            (mid_lon - w / 2, mid_lat + h / 2),
            (mid_lon + w / 2, mid_lat + h / 2),
            (mid_lon + w / 2, mid_lat - h / 2),
        ]),
    ]
    residential_gdf = gpd.GeoDataFrame(
        {"building": ["residential", "apartments", "house"], "geometry": polygons},
        crs="EPSG:4326",
    )
    residential_gdf = residential_gdf.assign(
        centroid=residential_gdf.geometry.apply(lambda g: g.centroid)
    )

    return {
        "graph": G,
        "amenities_gdf": amenities_gdf,
        "residential_gdf": residential_gdf,
    }


# ---------------------------------------------------------------------------
# _meters_from_speed_time
# ---------------------------------------------------------------------------


def test_meters_from_speed_time_standard():
    """5 km/h for 15 min = 1250 m."""
    assert _walk_distance_m(5.0, 15) == pytest.approx(1250.0)


def test_meters_from_speed_time_fast():
    """10 km/h for 30 min = 5000 m."""
    assert _walk_distance_m(10.0, 30) == pytest.approx(5000.0)


def test_meters_from_speed_time_slow():
    """1 km/h for 5 min ≈ 83.33 m."""
    assert _walk_distance_m(1.0, 5) == pytest.approx(1000 / 60 * 5, rel=1e-4)


# ---------------------------------------------------------------------------
# _score_to_grade  (imported via router for grade boundary tests)
# ---------------------------------------------------------------------------


def test_score_to_grade_boundaries():
    """Import grade helper from router and verify all boundaries."""
    from routers.analyze import _score_to_grade

    assert _score_to_grade(100) == "A"
    assert _score_to_grade(90) == "A"
    assert _score_to_grade(89.9) == "B"
    assert _score_to_grade(80) == "B"
    assert _score_to_grade(79.9) == "C"
    assert _score_to_grade(70) == "C"
    assert _score_to_grade(69.9) == "D"
    assert _score_to_grade(60) == "D"
    assert _score_to_grade(59.9) == "F"
    assert _score_to_grade(0) == "F"


# ---------------------------------------------------------------------------
# _geometry_to_geojson
# ---------------------------------------------------------------------------


def test_geometry_to_geojson_point():
    """Point geometry must produce a 'Point' GeoJSON dict."""
    pt = Point(1.0, 2.0)
    result = _geometry_to_geojson(pt)
    assert result["type"] == "Point"
    # shapely.geometry.mapping returns tuples for coordinates
    assert tuple(result["coordinates"]) == (1.0, 2.0)


def test_geometry_to_geojson_polygon():
    """Polygon geometry must produce a 'Polygon' GeoJSON dict."""
    poly = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    result = _geometry_to_geojson(poly)
    assert result["type"] == "Polygon"
    # coordinates may be tuples-of-tuples from shapely mapping — check iterable
    coords = result["coordinates"]
    assert hasattr(coords, "__iter__")
    assert len(coords) >= 1  # at least the exterior ring


# ---------------------------------------------------------------------------
# _compute_isochrone_polygon
# ---------------------------------------------------------------------------


def _make_grid_graph(n: int = 5, edge_length: float = 100.0):
    """Create a small grid MultiDiGraph for isochrone tests."""
    G = nx.MultiDiGraph()
    for i in range(n):
        for j in range(n):
            node = i * n + j
            G.add_node(node, x=float(j) * 0.001, y=float(i) * 0.001)
    for i in range(n):
        for j in range(n):
            node = i * n + j
            if j + 1 < n:
                G.add_edge(node, node + 1, length=edge_length)
                G.add_edge(node + 1, node, length=edge_length)
            if i + 1 < n:
                G.add_edge(node, node + n, length=edge_length)
                G.add_edge(node + n, node, length=edge_length)
    return G


def test_compute_isochrone_polygon_returns_polygon():
    """Should return a Polygon when enough reachable nodes exist."""
    G = _make_grid_graph()
    poly = _isochrone_polygon(G, center_node=12, walk_dist_m=500.0)
    assert poly is not None
    assert not poly.is_empty


def test_compute_isochrone_polygon_returns_none_for_isolated_node():
    """Should return None when the node has no reachable neighbours."""
    G = nx.MultiDiGraph()
    G.add_node(0, x=0.0, y=0.0)  # isolated node
    result = _isochrone_polygon(G, center_node=0, walk_dist_m=1000.0)
    assert result is None


# ---------------------------------------------------------------------------
# _compute_accessibility_sync — with no amenities
# ---------------------------------------------------------------------------


def test_compute_accessibility_no_amenities():
    """With an empty amenities GDF, score must be 0 and GeoJSON must be empty."""
    G = _make_grid_graph()
    amenities_gdf = gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))
    poly = Polygon([(0, 0), (0.01, 0), (0.01, 0.01), (0, 0.01)])
    residential_gdf = gpd.GeoDataFrame(
        {"building": ["residential"], "geometry": [poly]}, crs="EPSG:4326"
    )
    residential_gdf = residential_gdf.assign(centroid=residential_gdf.geometry.apply(lambda g: g.centroid))

    result = _compute_accessibility_sync(
        graph=G,
        amenities_gdf=amenities_gdf,
        residential_gdf=residential_gdf,
        walking_speed_kmh=5.0,
        walk_minutes=15,
        bbox=(0.0, 0.0, 0.01, 0.01),
    )

    assert result["coverage_pct"] == 0.0
    assert result["amenity_count"] == 0
    assert result["isochrone_geojson"]["features"] == []
    assert result["amenity_geojson"]["features"] == []


def test_compute_accessibility_no_residential():
    """With no residential buildings, score must be 0 and residential GeoJSON empty."""
    G = _make_grid_graph()
    amenities_gdf = gpd.GeoDataFrame(
        {"geometry": [Point(0.002, 0.002)]}, crs="EPSG:4326"
    )
    residential_gdf = gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))

    result = _compute_accessibility_sync(
        graph=G,
        amenities_gdf=amenities_gdf,
        residential_gdf=residential_gdf,
        walking_speed_kmh=5.0,
        walk_minutes=15,
        bbox=(0.0, 0.0, 0.01, 0.01),
    )

    assert result["coverage_pct"] == 0.0
    assert result["total_residential"] == 0
    assert result["residential_geojson"]["features"] == []


# ---------------------------------------------------------------------------
# _compute_accessibility_sync — end-to-end with mock data
# ---------------------------------------------------------------------------


def test_compute_accessibility_with_mock_data():
    """End-to-end test using _generate_mock_data; should return a valid result dict."""
    bbox = (-0.1126, 51.5027, -0.0926, 51.5227)
    mock = _generate_mock_data(bbox, "hospital")

    result = _compute_accessibility_sync(
        graph=mock["graph"],
        amenities_gdf=mock["amenities_gdf"],
        residential_gdf=mock["residential_gdf"],
        walking_speed_kmh=5.0,
        walk_minutes=15,
        bbox=bbox,
    )

    # Structural checks
    assert "coverage_pct" in result
    assert "total_residential" in result
    assert "covered_residential" in result
    assert "amenity_count" in result

    for key in ("isochrone_geojson", "amenity_geojson", "residential_geojson"):
        assert result[key]["type"] == "FeatureCollection"
        assert isinstance(result[key]["features"], list)

    # Logical checks
    assert 0 <= result["coverage_pct"] <= 100
    assert result["total_residential"] >= 0
    assert result["covered_residential"] <= result["total_residential"]


def test_geojson_residential_features_have_covered_property():
    """Each residential feature must have a 'covered' boolean property."""
    bbox = (-0.1126, 51.5027, -0.0926, 51.5227)
    mock = _generate_mock_data(bbox, "park")

    result = _compute_accessibility_sync(
        graph=mock["graph"],
        amenities_gdf=mock["amenities_gdf"],
        residential_gdf=mock["residential_gdf"],
        walking_speed_kmh=5.0,
        walk_minutes=15,
        bbox=bbox,
    )

    for feature in result["residential_geojson"]["features"]:
        assert "covered" in feature["properties"]
        assert isinstance(feature["properties"]["covered"], bool)


# ---------------------------------------------------------------------------
# compute_accessibility (async wrapper)
# ---------------------------------------------------------------------------


def test_compute_accessibility_async_wrapper():
    """Async wrapper must return the same result dict as the sync version."""
    bbox = (-0.1126, 51.5027, -0.0926, 51.5227)
    mock = _generate_mock_data(bbox, "hospital")

    async def _run():
        return await compute_accessibility(
            osm_data=mock,
            amenity="hospital",
            walking_speed_kmh=5.0,
            walk_minutes=15,
            bbox=bbox,
        )

    result = asyncio.run(_run())
    assert "coverage_pct" in result
    assert "isochrone_geojson" in result


# ---------------------------------------------------------------------------
# WalkNetwork — sparse Dijkstra must match NetworkX ego_graph
# ---------------------------------------------------------------------------


def test_walk_network_keeps_shortest_parallel_edge():
    from services.accessibility import WalkNetwork

    G = nx.MultiDiGraph()
    G.add_node("a", x=0.0, y=0.0)
    G.add_node("b", x=1.0, y=0.0)
    G.add_edge("a", "b", length=500)
    G.add_edge("a", "b", length=100)  # parallel, shorter
    net = WalkNetwork.from_graph(G)
    assert net.adjacency[0, 1] == 100


def test_isochrones_match_networkx_ego_graph():
    """Reachable node sets from csgraph Dijkstra equal NetworkX's ego_graph."""
    import numpy as np
    from scipy.sparse.csgraph import dijkstra

    from services.accessibility import WalkNetwork

    rng = np.random.default_rng(42)
    G = nx.MultiDiGraph()
    n = 300
    for i in range(n):
        G.add_node(i, x=float(rng.random()), y=float(rng.random()))
    for _ in range(1200):
        u, v = (int(x) for x in rng.integers(0, n, size=2))
        G.add_edge(u, v, length=float(rng.uniform(10, 300)))

    net = WalkNetwork.from_graph(G)
    sources = np.array([0, 17, 123])
    dist = dijkstra(net.adjacency, directed=True, indices=sources, limit=700.0)
    for row, src in zip(dist, sources):
        expected = set(nx.ego_graph(G, int(src), radius=700.0, distance="length").nodes)
        actual = {int(net.node_ids[i]) for i in np.flatnonzero(np.isfinite(row))}
        assert actual == expected


def test_compute_accessibility_accepts_prebuilt_network():
    from services.accessibility import WalkNetwork

    bbox = (-0.1126, 51.5027, -0.0926, 51.5227)
    data = _generate_mock_data(bbox, "hospital")
    from_graph = _compute_accessibility_sync(
        data["graph"], data["amenities_gdf"], data["residential_gdf"], 5.0, 15, bbox
    )
    from_net = _compute_accessibility_sync(
        WalkNetwork.from_graph(data["graph"]),
        data["amenities_gdf"], data["residential_gdf"], 5.0, 15, bbox,
    )
    assert from_graph == from_net


# ---------------------------------------------------------------------------
# _compute_overview_sync — all amenity types at once
# ---------------------------------------------------------------------------


def _overview_inputs():
    bbox = (-0.1126, 51.5027, -0.0926, 51.5227)
    data = _generate_mock_data(bbox, "hospital")
    empty = data["amenities_gdf"].iloc[0:0]
    by_type = {
        "hospital": data["amenities_gdf"],          # reaches the centre building
        "school": data["amenities_gdf"].iloc[[0]],  # centre amenity only
        "library": empty,                           # nothing nearby
    }
    return bbox, data, by_type


def test_overview_per_type_matches_single_analysis():
    from services.accessibility import _compute_overview_sync

    bbox, data, by_type = _overview_inputs()
    overview = _compute_overview_sync(data["graph"], by_type, data["residential_gdf"], 5.0, 15)

    for item in overview["per_amenity"]:
        single = _compute_accessibility_sync(
            data["graph"], by_type[item["amenity_type"]], data["residential_gdf"], 5.0, 15, bbox
        )
        assert item["coverage_pct"] == single["coverage_pct"]
        assert item["covered_buildings"] == single["covered_residential"]


def test_overview_score_distribution_and_masks_are_consistent():
    from services.accessibility import _compute_overview_sync

    _, data, by_type = _overview_inputs()
    out = _compute_overview_sync(data["graph"], by_type, data["residential_gdf"], 5.0, 15)
    n_types = len(by_type)
    features = out["residential_geojson"]["features"]

    assert out["amenity_types"] == list(by_type)
    assert sum(out["distribution"]) == out["total_residential"] == len(features)
    assert len(out["distribution"]) == n_types + 1

    reached = [f["properties"]["reached"] for f in features]
    for f in features:
        assert bin(f["properties"]["reached_mask"]).count("1") == f["properties"]["reached"]
    assert out["score"] == round(sum(reached) / (len(reached) * n_types) * 100, 2)
    # The library type is empty, so nobody can reach all three.
    assert out["full_access_pct"] == 0.0
    assert all(f["properties"]["reached_mask"] & 0b100 == 0 for f in features)


def test_overview_tags_amenity_features_with_type():
    from services.accessibility import _compute_overview_sync

    _, data, by_type = _overview_inputs()
    out = _compute_overview_sync(data["graph"], by_type, data["residential_gdf"], 5.0, 15)
    types = [f["properties"]["amenity_type"] for f in out["amenity_geojson"]["features"]]
    assert types.count("hospital") == 2 and types.count("school") == 1


def test_overview_with_no_residential():
    from services.accessibility import _compute_overview_sync

    _, data, by_type = _overview_inputs()
    empty_res = data["residential_gdf"].iloc[0:0]
    out = _compute_overview_sync(data["graph"], by_type, empty_res, 5.0, 15)
    assert out["score"] == 0.0 and out["distribution"] == [0, 0, 0, 0]
