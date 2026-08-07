"""
OSM Data Service
================
Fetches road networks and amenity POIs from OpenStreetMap
using OSMnx (Overpass API backend).
"""

import asyncio
import logging
from functools import partial
from typing import Any

import geopandas as gpd
import osmnx as ox

logger = logging.getLogger(__name__)

# OSMnx amenity tags for each supported amenity type
AMENITY_TAGS: dict[str, dict[str, Any]] = {
    "hospital": {"amenity": "hospital"},
    "school": {"amenity": ["school", "university", "college"]},
    "pharmacy": {"amenity": "pharmacy"},
    "supermarket": {"shop": ["supermarket", "grocery"]},
    "park": {"leisure": ["park", "nature_reserve", "garden"]},
    "library": {"amenity": "library"},
}

# Tags identifying residential buildings/areas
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


def _fetch_graph_sync(bbox: tuple[float, float, float, float]) -> Any:
    """
    Synchronous: download walkable street graph for bbox.
    bbox = (left, bottom, right, top) — OSMnx convention.
    """
    left, bottom, right, top = bbox
    logger.info("Fetching walk graph: L=%.4f B=%.4f R=%.4f T=%.4f", left, bottom, right, top)
    G = ox.graph_from_bbox(
        bbox=bbox,
        network_type="walk",
        simplify=True,
        retain_all=False,
    )
    logger.info("Graph fetched: %d nodes, %d edges", len(G.nodes), len(G.edges))
    return G


def _fetch_amenities_sync(
    bbox: tuple[float, float, float, float],
    amenity: str,
) -> gpd.GeoDataFrame:
    """
    Synchronous: fetch amenity POIs as GeoDataFrame.
    bbox = (left, bottom, right, top)
    """
    tags = AMENITY_TAGS[amenity]
    logger.info("Fetching amenities (type=%s) for bbox", amenity)
    try:
        gdf = ox.features_from_bbox(
            bbox=bbox,
            tags=tags,
        )
        # Keep only point geometries (nodes) and polygons (areas like parks)
        gdf = gdf[gdf.geometry.geom_type.isin(["Point", "Polygon", "MultiPolygon"])]
        # For polygons, use centroid as the representative point
        gdf = gdf.copy()
        gdf["geometry"] = gdf.geometry.apply(
            lambda g: g.centroid if g.geom_type != "Point" else g
        )
        gdf = gdf.reset_index(drop=True)
        logger.info("Fetched %d amenity features", len(gdf))
        return gdf
    except Exception as exc:
        logger.warning("No amenities found for type=%s: %s", amenity, exc)
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))


def _fetch_residential_sync(
    bbox: tuple[float, float, float, float],
) -> gpd.GeoDataFrame:
    """
    Synchronous: fetch residential buildings as GeoDataFrame.
    bbox = (left, bottom, right, top)
    """
    logger.info("Fetching residential buildings for bbox")
    try:
        gdf = ox.features_from_bbox(
            bbox=bbox,
            tags=RESIDENTIAL_TAGS,
        )
        gdf = gdf[gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon", "Point"])]
        # Use centroids as representative points for spatial join
        gdf = gdf.copy()
        gdf["centroid"] = gdf.geometry.apply(
            lambda g: g.centroid if g.geom_type != "Point" else g
        )
        gdf = gdf.reset_index(drop=True)
        logger.info("Fetched %d residential building features", len(gdf))
        return gdf
    except Exception as exc:
        logger.warning("No residential buildings found: %s", exc)
        return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs="EPSG:4326"))


async def fetch_osm_data(
    bbox: tuple[float, float, float, float],
    amenity: str,
) -> dict[str, Any]:
    """
    Async wrapper: fetch road graph, amenities, and residential buildings
    from OSM concurrently.

    Args:
        bbox: (min_lon, min_lat, max_lon, max_lat)
        amenity: amenity key from AMENITY_TAGS

    Returns:
        dict with keys: "graph", "amenities_gdf", "residential_gdf"
    """
    import os
    if os.getenv("USE_MOCK_DATA") == "1":
        logger.info("Using MOCK data for bbox %s", bbox)
        return _generate_mock_data(bbox, amenity)

    loop = asyncio.get_event_loop()

    graph_task = loop.run_in_executor(
        None, partial(_fetch_graph_sync, bbox)
    )
    amenities_task = loop.run_in_executor(
        None, partial(_fetch_amenities_sync, bbox, amenity)
    )
    residential_task = loop.run_in_executor(
        None, partial(_fetch_residential_sync, bbox)
    )

    graph, amenities_gdf, residential_gdf = await asyncio.gather(
        graph_task, amenities_task, residential_task
    )

    return {
        "graph": graph,
        "amenities_gdf": amenities_gdf,
        "residential_gdf": residential_gdf,
    }


def _generate_mock_data(bbox: tuple[float, float, float, float], amenity: str) -> dict[str, Any]:
    import networkx as nx
    from shapely.geometry import Point, Polygon

    left, bottom, right, top = bbox
    mid_lon = (left + right) / 2
    mid_lat = (bottom + top) / 2

    # Mock Graph
    G = nx.MultiDiGraph()
    G.graph["crs"] = "epsg:4326"
    
    G.add_node(1, x=left, y=bottom)
    G.add_node(2, x=right, y=bottom)
    G.add_node(3, x=left, y=top)
    G.add_node(4, x=right, y=top)
    G.add_node(5, x=mid_lon, y=mid_lat)
    
    # Fully connected star graph to center
    for i in range(1, 5):
        G.add_edge(i, 5, length=400)
        G.add_edge(5, i, length=400)

    # Mock Amenities
    amenities_gdf = gpd.GeoDataFrame({
        "amenity_id": ["mock_1", "mock_2"],
        "name": [f"Mock {amenity.capitalize()} A", f"Mock {amenity.capitalize()} B"],
        "geometry": [
            Point(mid_lon, mid_lat),
            Point(left + (right - left) * 0.25, bottom + (top - bottom) * 0.25)
        ]
    }, crs="EPSG:4326")

    # Mock Residential
    w = (right - left) * 0.1
    h = (top - bottom) * 0.1
    poly1 = Polygon([(left, bottom), (left, bottom+h), (left+w, bottom+h), (left+w, bottom)])
    poly2 = Polygon([(right-w, top-h), (right-w, top), (right, top), (right, top-h)])
    poly3 = Polygon([(mid_lon-w/2, mid_lat-h/2), (mid_lon-w/2, mid_lat+h/2), (mid_lon+w/2, mid_lat+h/2), (mid_lon+w/2, mid_lat-h/2)])
    
    residential_gdf = gpd.GeoDataFrame({
        "building": ["residential", "apartments", "house"],
        "geometry": [poly1, poly2, poly3],
    }, crs="EPSG:4326")
    residential_gdf["centroid"] = residential_gdf.geometry.apply(lambda g: g.centroid)

    return {
        "graph": G,
        "amenities_gdf": amenities_gdf,
        "residential_gdf": residential_gdf,
    }
