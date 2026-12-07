# 🏙️ 15-Minute City Community Analyzer

> **Map<>Kathon 2026** — An open-source tool powered by OpenStreetMap that measures walkability and urban accessibility for any neighborhood on Earth.

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![OpenStreetMap](https://img.shields.io/badge/Data-OpenStreetMap-blue.svg)](https://www.openstreetmap.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Frontend-Next.js_14-black.svg)](https://nextjs.org/)

**15-Minute City Community Analyzer** is an open-source web app that scores how walkable any neighborhood is. It uses OpenStreetMap data to compute 15-minute walking isochrones around essential amenities (hospitals, schools, pharmacies, supermarkets, parks, libraries). It then shows the share of residential buildings within reach as a 0–100 score and letter grade on an interactive map. Built with FastAPI + OSMnx on the backend and Next.js + Mapbox GL on the frontend.

---

## 🌍 What is a 15-Minute City?

The **15-Minute City** concept — popularized by urban planner Carlos Moreno — proposes that every resident should be able to reach all essential daily needs (healthcare, education, food, parks, transit) within a **15-minute walk or bike ride** from home.

This tool lets residents, urban planners, and policymakers **measure that promise against reality** using real OpenStreetMap data. Select any city, choose which amenities matter to you, and instantly see an accessibility score and an interactive map showing which neighborhoods are truly walkable.

---

## ✨ Features

- 🗺️ **Interactive Map** — Mapbox GL JS renders isochrone walk-time polygons, amenity markers, and residential building coverage
- 📊 **Accessibility Score** — A simple 0–100 score + letter grade showing how walkable a neighborhood is
- 🏥 **6 Amenity Types** — Hospitals, Schools, Pharmacies, Supermarkets, Parks, Libraries
- 🌐 **Live OSM Data** — Fetches real road networks and points-of-interest directly from OpenStreetMap via the Overpass API
- 🚀 **Fast & Reproducible** — Fully containerized with Docker Compose; deployable to Google Cloud Run in minutes
- 🔓 **100% Open Source** — MIT licensed, no proprietary data, fully reproducible

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│                     Browser (User)                       │
│  Next.js 14 + Mapbox GL JS + shadcn/ui + Recharts       │
└─────────────────────┬───────────────────────────────────┘
                      │ HTTP POST /analyze (JSON)
                      ▼
┌─────────────────────────────────────────────────────────┐
│              FastAPI Backend (Python)                     │
│  OSMnx → Overpass API → GeoPandas → Isochrone Calc     │
│  Returns: GeoJSON + accessibility score                  │
└─────────────────────┬───────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────┐
│           OpenStreetMap / Overpass API                   │
│  (road networks, amenity POIs, residential buildings)    │
└─────────────────────────────────────────────────────────┘
```

### Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | Next.js 14, TypeScript, Tailwind CSS, shadcn/ui |
| Mapping | Mapbox GL JS |
| Charts | Recharts |
| Backend | Python 3.11, FastAPI |
| Geospatial | OSMnx, GeoPandas, Shapely |
| Data Source | OpenStreetMap (via Overpass API) |
| Containerization | Docker, Docker Compose |
| Deployment | Google Cloud Run |

---

## 🚀 Quick Start (Docker Compose)

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed
- A free [Mapbox API token](https://account.mapbox.com/)

### 1. Clone the repository
```bash
git clone https://github.com/<your-org>/minutecity.git
cd minutecity
```

### 2. Set environment variables
```bash
# Frontend
cp frontend/.env.local.example frontend/.env.local
# Edit frontend/.env.local and add your Mapbox token:
# NEXT_PUBLIC_MAPBOX_TOKEN=pk.eyJ1Ijoi...

# Backend (no secrets required — uses public Overpass API)
cp backend/.env.example backend/.env
```

### 3. Start everything
```bash
docker-compose up --build
```

| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| Backend API | http://localhost:8000 |
| API Docs (Swagger) | http://localhost:8000/docs |

---

## 🛠️ Local Development (Without Docker)

### Backend
```bash
cd backend
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
cp .env.local.example .env.local
# Add your NEXT_PUBLIC_MAPBOX_TOKEN
npm run dev
```

---

## 📡 API Reference

### `POST /analyze`

Analyzes walkability for a geographic area.

**Request Body:**
```json
{
  "bbox": [-0.1276, 51.5074, -0.0776, 51.5274],
  "amenity": "hospital",
  "walking_speed_kmh": 5.0,
  "walk_minutes": 15
}
```

| Field | Type | Description |
|-------|------|-------------|
| `bbox` | `[float, float, float, float]` | `[minLon, minLat, maxLon, maxLat]` |
| `amenity` | `string` | One of: `hospital`, `school`, `pharmacy`, `supermarket`, `park`, `library` |
| `walking_speed_kmh` | `float` | Walking speed in km/h (default: `5.0`) |
| `walk_minutes` | `int` | Isochrone radius in minutes (default: `15`) |

**Response:**
```json
{
  "score": 74.2,
  "grade": "B",
  "summary": {
    "total_residential_buildings": 1240,
    "covered_buildings": 921,
    "coverage_pct": 74.2,
    "amenity_count": 8,
    "amenity_type": "hospital"
  },
  "isochrone_geojson": { "type": "FeatureCollection", "features": [...] },
  "amenity_geojson": { "type": "FeatureCollection", "features": [...] },
  "residential_geojson": { "type": "FeatureCollection", "features": [...] }
}
```

### `GET /health`

Returns `{"status": "ok"}`. Use for container health checks.

### `GET /docs`

Interactive Swagger UI with full API documentation.

---

## 🗺️ How the Score is Calculated

1. **Fetch Road Network** — OSMnx downloads the walkable street graph for the bounding box from OpenStreetMap
2. **Find Amenities** — POIs of the selected type are fetched from Overpass API
3. **Compute Isochrones** — For each amenity, OSMnx calculates the set of nodes reachable within 15 minutes at walking speed, then generates a convex-hull polygon (isochrone)
4. **Find Residential Buildings** — Buildings tagged `building=residential` or `building=apartments` in OSM
5. **Calculate Coverage** — GeoPandas spatial join identifies which residential buildings fall inside any isochrone
6. **Score = Coverage %** — A score of 74 means 74% of residential buildings in the area are within a 15-minute walk of the selected amenity type

---

## ☁️ Deploy to Google Cloud Run

See [`deploy/README.md`](deploy/README.md) for the full step-by-step guide.

**Quick deploy:**
```bash
# Set your project
export GCP_PROJECT_ID=your-project-id
export GCP_REGION=us-central1

# Build and deploy
./deploy/deploy.sh
```

---

## 📂 Repository Structure

```
minutecity/
├── frontend/               # Next.js 14 frontend
│   ├── app/                # App Router pages
│   ├── components/         # UI components
│   ├── lib/                # API client, utilities
│   └── Dockerfile
├── backend/                # FastAPI backend
│   ├── routers/            # API route handlers
│   ├── services/           # OSMnx, accessibility logic
│   └── Dockerfile
├── deploy/                 # Cloud Run deployment
│   ├── deploy.sh
│   ├── cloudrun.yaml
│   └── README.md
├── docker-compose.yml      # Local dev orchestration
└── README.md
```

---

## 🤝 Contributing

This project is open source and contributions are welcome. Please read our contributing guidelines and submit pull requests against the `main` branch.

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

## 🙏 Acknowledgements

- [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) for the incredible open geospatial dataset
- [OSMnx](https://github.com/gboeing/osmnx) by Geoff Boeing for the network analysis library
- Carlos Moreno for the 15-Minute City concept
