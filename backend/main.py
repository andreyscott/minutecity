"""
15-Minute City Community Analyzer — FastAPI Backend
Main application entry point.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv

# Load .env before importing services: they read their settings at import time.
load_dotenv()

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from routers import analyze  # noqa: E402
from services.osm_service import get_cache_info, get_regions, prewarm  # noqa: E402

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

# Lagos preset by default. Separate several bboxes with ";".
DEFAULT_PREWARM = "3.355,6.43,3.455,6.51"


def _parse_bboxes(raw: str) -> list[tuple[float, float, float, float]]:
    bboxes = []
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            values = tuple(float(v) for v in chunk.split(","))
        except ValueError:
            logger.warning("Ignoring malformed pre-warm bbox %r", chunk)
            continue
        if len(values) == 4:
            bboxes.append(values)  # type: ignore[arg-type]
        else:
            logger.warning("Ignoring malformed pre-warm bbox %r", chunk)
    return bboxes


# ---------------------------------------------------------------------------
# Lifespan (startup / shutdown hooks)
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: discover PBF regions and pre-warm the cache in the background."""
    regions = get_regions()
    if not regions:
        logger.warning(
            "No .pbf files found in the data directory. Download a regional "
            "extract from https://download.geofabrik.de/ into backend/data/."
        )

    # PREWARM_BBOXES (";"-separated) supersedes the older single PREWARM_BBOX.
    raw = os.getenv("PREWARM_BBOXES") or os.getenv("PREWARM_BBOX") or DEFAULT_PREWARM
    bboxes = _parse_bboxes(raw) if raw.lower() not in ("", "0", "none", "off") else []
    task = asyncio.create_task(prewarm(bboxes)) if regions and bboxes else None
    yield
    if task is not None and not task.done():
        task.cancel()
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

# GeoJSON compresses ~5-10x; this matters most for large building layers.
app.add_middleware(GZipMiddleware, minimum_size=1024)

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
    """Return the current state of the area cache (memory and disk)."""
    return JSONResponse(get_cache_info())


@app.get("/regions", tags=["Health"])
async def regions():
    """List the regions that have local OSM data, with their coverage bbox."""
    return JSONResponse(
        [{"name": r.name, "bbox": list(r.bounds)} for r in get_regions()]
    )


@app.get("/", tags=["Health"])
async def root():
    return JSONResponse(
        {
            "name": "15-Minute City Community Analyzer API",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/health",
            "regions": "/regions",
        }
    )
