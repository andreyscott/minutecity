# Backend — API Documentation & Setup Guide

## 15-Minute City Community Analyzer — Python/FastAPI Backend

This service provides geospatial analysis of OpenStreetMap data to compute 15-minute walkability scores for any urban area.

---

## Table of Contents

- [Quick Start](#quick-start)
- [API Reference](#api-reference)
- [How the Algorithm Works](#how-the-algorithm-works)
- [Configuration](#configuration)
- [Development Guide](#development-guide)
- [Docker](#docker)
- [Testing](#testing)

---

## Quick Start

### Prerequisites

- Python 3.11+
- `pip` or `conda`

### Install & Run

```bash
cd backend

# Create virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy environment file
cp .env.example .env

# Start the server
uvicorn main:app --reload --port 8000
```

The API will be available at:
- **API root**: http://localhost:8000
- **Interactive docs (Swagger UI)**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **Health check**: http://localhost:8000/health

---

## API Reference

### `POST /analyze`

The primary endpoint. Analyzes 15-minute walkability for a geographic bounding box.

**URL:** `POST http://localhost:8000/analyze`

**Content-Type:** `application/json`

#### Request Body

```json
{
  "bbox": [-0.1276, 51.5074, -0.0776, 51.5274],
  "amenity": "hospital",
  "walking_speed_kmh": 5.0,
  "walk_minutes": 15
}
```

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `bbox` | `[float, float, float, float]` | ✅ | — | `[minLon, minLat, maxLon, maxLat]` in WGS-84 |
| `amenity` | `string` | ✅ | — | Amenity type (see supported values below) |
| `walking_speed_kmh` | `float` | ❌ | `5.0` | Walking speed in km/h. Range: 1–15 |
| `walk_minutes` | `int` | ❌ | `15` | Walk-time radius in minutes. Range: 5–30 |

**Supported `amenity` values:**

| Value | Description |
|-------|-------------|
| `hospital` | Hospitals and clinics |
| `school` | Schools, universities, colleges |
| `pharmacy` | Pharmacies and chemists |
| `supermarket` | Supermarkets and grocery stores |
| `park` | Parks, gardens, nature reserves |
| `library` | Public libraries |

**Constraints:**
- Bounding box maximum span: **0.5 degrees** (~55 km). Larger areas will be rejected with a 422 error.
- For best performance, keep the area to a neighbourhood or district (~0.1–0.2 degrees).

#### Response Body

```json
{
  "score": 74.2,
  "grade": "B",
  "summary": {
    "total_residential_buildings": 1240,
    "covered_buildings": 921,
    "coverage_pct": 74.2,
    "amenity_count": 8,
    "amenity_type": "hospital",
    "amenity_label": "Hospitals",
    "walk_minutes": 15,
    "walking_speed_kmh": 5.0
  },
  "isochrone_geojson": {
    "type": "FeatureCollection",
    "features": [
      {
        "type": "Feature",
        "geometry": { "type": "Polygon", "coordinates": [[...]] },
        "properties": {
          "amenity_index": 0,
          "walk_minutes": 15,
          "walk_distance_m": 1250
        }
      }
    ]
  },
  "amenity_geojson": {
    "type": "FeatureCollection",
    "features": [
      {
        "type": "Feature",
        "geometry": { "type": "Point", "coordinates": [-0.12, 51.51] },
        "properties": { "amenity_id": "0", "name": "St. Bart's Hospital" }
      }
    ]
  },
  "residential_geojson": {
    "type": "FeatureCollection",
    "features": [
      {
        "type": "Feature",
        "geometry": { "type": "Polygon", "coordinates": [[...]] },
        "properties": { "covered": true, "building": "residential" }
      }
    ]
  }
}
```

| Field | Type | Description |
|-------|------|-------------|
| `score` | `float` | Accessibility score 0–100 (= `coverage_pct`) |
| `grade` | `string` | Letter grade: `A` (90–100), `B` (80–89), `C` (70–79), `D` (60–69), `F` (<60) |
| `summary` | `object` | Key metrics |
| `isochrone_geojson` | `GeoJSON FeatureCollection` | Walk-time polygons for each amenity |
| `amenity_geojson` | `GeoJSON FeatureCollection` | Point markers for each amenity |
| `residential_geojson` | `GeoJSON FeatureCollection` | Residential buildings, each tagged `covered: true/false` |

#### Error Codes

| Code | Cause |
|------|-------|
| `422` | Invalid request (bad bbox, unsupported amenity, bbox too large) |
| `504` | Overpass API timeout — try a smaller area or retry |
| `500` | Unexpected server error |

#### Example — cURL

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "bbox": [-0.1276, 51.5074, -0.0776, 51.5274],
    "amenity": "hospital",
    "walking_speed_kmh": 5.0,
    "walk_minutes": 15
  }'
```

#### Example — Python

```python
import httpx

response = httpx.post(
    "http://localhost:8000/analyze",
    json={
        "bbox": [-0.1276, 51.5074, -0.0776, 51.5274],
        "amenity": "hospital",
        "walking_speed_kmh": 5.0,
        "walk_minutes": 15,
    },
)
data = response.json()
print(f"Score: {data['score']}/100 ({data['grade']})")
```

---

### `GET /health`

Health check for container orchestrators.

**Response:** `{"status": "ok"}` with HTTP 200.

---

## How the Algorithm Works

### Step 1: Fetch Road Network
OSMnx downloads the **walkable street graph** for the bounding box from OpenStreetMap via the Overpass API. This is a directed graph where nodes are street intersections and edges are street segments with a `length` attribute in metres.

### Step 2: Fetch Amenity POIs
Using `osmnx.features_from_bbox()` with the appropriate OSM tags (e.g., `amenity=hospital`), the service fetches all relevant points of interest in the area. Polygon geometries (e.g., hospital campuses) are reduced to their centroid.

### Step 3: Compute Isochrones
For each amenity:
1. The amenity centroid is snapped to the nearest road network node using `osmnx.nearest_nodes()`.
2. `networkx.ego_graph()` finds all graph nodes reachable within the **walk distance** (= `walking_speed_kmh × 1000/60 × walk_minutes` metres) by following edges, respecting their lengths.
3. The convex hull of those reachable nodes becomes the isochrone polygon.

Walk distance at default settings: `5 km/h × 1000/60 × 15 min = 1,250 metres`.

### Step 4: Residential Building Coverage
OSMnx fetches buildings tagged as `building=residential`, `building=apartments`, etc. The centroid of each residential building is tested against the **merged union** of all isochrone polygons using GeoPandas `contains()`.

### Step 5: Score Calculation
```
Score = (covered_residential_buildings / total_residential_buildings) × 100
```

A score of 0 means no residential buildings are within a 15-minute walk of any amenity of the selected type. A score of 100 means all are covered.

---

## Configuration

All configuration is via environment variables (`.env` file):

| Variable | Default | Description |
|----------|---------|-------------|
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated list of allowed frontend origins |
| `OSMNX_CACHE_DIR` | `./cache` | Directory for OSMnx Overpass API response cache |
| `OSMNX_USE_CACHE` | `1` | Set to `0` to disable caching (forces fresh API calls) |
| `LOG_LEVEL` | `INFO` | Python logging level |

---

## Development Guide

### Project Structure

```
backend/
├── main.py                 # FastAPI app entry point
├── routers/
│   ├── __init__.py
│   └── analyze.py          # POST /analyze endpoint
├── services/
│   ├── __init__.py
│   ├── osm_service.py      # OSMnx data fetching
│   └── accessibility.py    # Isochrone + score computation
├── tests/
│   └── test_accessibility.py
├── .env.example
├── requirements.txt
├── Dockerfile
└── README.md
```

### Code Style

```bash
pip install ruff black
ruff check .
black .
```

---

## Docker

### Build

```bash
docker build -t minutecity-backend ./backend
```

### Run

```bash
docker run -p 8000:8000 \
  -e CORS_ORIGINS=http://localhost:3000 \
  minutecity-backend
```

### With Docker Compose (from repo root)

```bash
docker-compose up --build
```

---

## Testing

```bash
cd backend
pip install pytest httpx
pytest tests/ -v
```

---

## Data Attribution

All geospatial data is sourced from **OpenStreetMap**, © OpenStreetMap contributors, licensed under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/).
