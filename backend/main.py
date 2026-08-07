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
    """Configure OSMnx settings on startup."""
    import osmnx as ox

    cache_dir = os.getenv("OSMNX_CACHE_DIR", "./cache")
    use_cache = os.getenv("OSMNX_USE_CACHE", "1") == "1"

    ox.settings.use_cache = use_cache
    ox.settings.cache_folder = cache_dir
    ox.settings.log_console = False
    ox.settings.timeout = int(os.getenv("OSMNX_TIMEOUT", "180"))

    overpass_endpoint = os.getenv("OVERPASS_ENDPOINT")
    if overpass_endpoint:
        if overpass_endpoint.endswith("/interpreter"):
            overpass_endpoint = overpass_endpoint[:-12]
        ox.settings.overpass_url = overpass_endpoint

    logger.info("OSMnx configured. cache=%s use_cache=%s endpoint=%s", cache_dir, use_cache, ox.settings.overpass_url)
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
