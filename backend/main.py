"""
15-Minute City Community Analyzer — FastAPI Backend
Main application entry point.
"""

import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from routers import analyze
from services.osm_service import get_cache_info

load_dotenv()

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lifespan (startup / shutdown hooks)
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Verify local PBF data file is present on startup."""
    pbf_path = os.getenv("PBF_FILE_PATH", "data/greater-london-latest.osm.pbf")
    if os.path.exists(pbf_path):
        size_mb = os.path.getsize(pbf_path) / (1024 * 1024)
        logger.info("PBF data file found: %s (%.1f MB)", pbf_path, size_mb)
    else:
        logger.warning(
            "PBF data file NOT found at '%s'. "
            "Download a regional extract from https://download.geofabrik.de/ "
            "and place it at the path configured by PBF_FILE_PATH.",
            pbf_path,
        )
    yield
    logger.info("Shutting down.")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="15-Minute City Community Analyzer API",
    description=(
        "Analyzes OpenStreetMap data to compute walkability scores and "
        "15-minute isochrone coverage for any urban area. "
        "Built for Map<>Kathon 2026."
    ),
    version="1.0.0",
    contact={
        "name": "Map<>Kathon 2026",
        "url": "https://github.com/andreyscott/minutecity",
    },
    license_info={"name": "MIT"},
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
origins = [o.strip() for o in raw_origins.split(",")]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
app.include_router(analyze.router, prefix="/analyze", tags=["Analyze"])


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
@app.get("/health", tags=["Health"])
async def health():
    """Container health check endpoint."""
    return JSONResponse({"status": "ok"})


@app.get("/cache-info", tags=["Health"])
async def cache_info():
    """Return the current state of the in-process PBF result cache."""
    return JSONResponse(get_cache_info())


@app.get("/", tags=["Health"])
async def root():
    return JSONResponse(
        {
            "name": "15-Minute City Community Analyzer API",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/health",
        }
    )
