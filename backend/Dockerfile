# syntax=docker/dockerfile:1
# =============================================================================
# 15-Minute City Analyzer — Backend Dockerfile
#
# Uses pyrosm to read local .osm.pbf files instead of live Overpass API calls.
# The data/ directory containing regional .pbf files is copied into the image.
# Image should be allocated at least 2GB RAM at runtime to load PBF files.
# =============================================================================

FROM python:3.11-slim AS base

# ─── System dependencies ──────────────────────────────────────────────────────
# pyrosm requires: build-essential (for Cython extensions), libgdal-dev,
# libgeos-dev, libspatialindex-dev (for geopandas rtree), and curl (healthcheck).
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgdal-dev \
    gdal-bin \
    libgeos-dev \
    libproj-dev \
    libspatialindex-dev \
    # pyrosm uses Cython — ensure gcc/g++ are available
    gcc \
    g++ \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ─── Python dependencies (cached layer) ───────────────────────────────────────
# Install pyrosm first on its own to take advantage of Docker layer caching.
# pyrosm's C-extension compilation is the slowest step — isolating it means
# unchanged application code rebuilds will skip this expensive step.
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir pyrosm>=0.6.2 \
    && pip install --no-cache-dir -r requirements.txt

# ─── Application code ─────────────────────────────────────────────────────────
COPY . .

# ─── Local PBF data ───────────────────────────────────────────────────────────
# The data/ directory should contain the regional .osm.pbf file(s) from
# Geofabrik (e.g. greater-london-latest.osm.pbf). These are large (~100MB+)
# and are intentionally included in the image rather than fetched at runtime.
# If data/ does not exist locally, the build will succeed but a warning will be
# logged at startup — download the file before building for production.
RUN mkdir -p /app/data
COPY data/ /app/data/

# ─── Bake the OSM area cache ──────────────────────────────────────────────────
# Parsing a PBF takes ~1 min per city. Doing it here, at build time, means no
# user ever waits for it: containers start with the preset cities already in
# /app/cache and load them in well under a second. Disable with
#   docker build --build-arg BAKE_OSM_CACHE=0 .
# A failed bake is non-fatal — those areas are parsed on first request instead.
ARG BAKE_OSM_CACHE=1
ENV OSM_CACHE_DIR=/app/cache
RUN if [ "$BAKE_OSM_CACHE" = "1" ]; then       python -m scripts.build_cache       || echo "WARNING: OSM cache bake failed; areas will be parsed on first request";     fi

# ─── Port ─────────────────────────────────────────────────────────────────────
EXPOSE 8000

# ─── Health check ─────────────────────────────────────────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# ─── Start ────────────────────────────────────────────────────────────────────
# 1 worker: the area cache and single-flight parsing live in-process, and each
# extra worker would hold its own copy of every cached area in memory.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
