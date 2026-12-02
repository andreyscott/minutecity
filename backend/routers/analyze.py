"""Router: /analyze — 15-minute walkability analysis endpoint."""

import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError, field_validator

from services.osm_service import RegionNotCoveredError, fetch_osm_data, fetch_osm_data_all
from services.accessibility import compute_accessibility, compute_overview

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

SUPPORTED_AMENITIES = {
    "hospital":    "Hospitals",
    "school":      "Schools",
    "pharmacy":    "Pharmacies",
    "supermarket": "Supermarkets",
    "park":        "Parks",
    "library":     "Libraries",
}


class AreaRequest(BaseModel):
    """Fields shared by every analysis: where, and how far people walk."""

    bbox: list[float] = Field(
        ...,
        min_length=4,
        max_length=4,
        description="Bounding box as [minLon, minLat, maxLon, maxLat]",
        examples=[[-0.1276, 51.5074, -0.0776, 51.5274]],
    )
    walking_speed_kmh: float = Field(
        default=5.0,
        ge=1.0,
        le=15.0,
        description="Walking speed in km/h (default: 5.0)",
    )
    walk_minutes: int = Field(
        default=15,
        ge=5,
        le=30,
        description="Isochrone walk time in minutes (default: 15)",
    )

    @field_validator("bbox")
    @classmethod
    def validate_bbox(cls, v: list[float]) -> list[float]:
        min_lon, min_lat, max_lon, max_lat = v
        if not (-180 <= min_lon <= 180 and -180 <= max_lon <= 180):
            raise ValueError("Longitude must be between -180 and 180")
        if not (-90 <= min_lat <= 90 and -90 <= max_lat <= 90):
            raise ValueError("Latitude must be between -90 and 90")
        if min_lon >= max_lon:
            raise ValueError("minLon must be less than maxLon")
        if min_lat >= max_lat:
            raise ValueError("minLat must be less than maxLat")
        # Prevent excessively large bounding boxes (performance guard)
        if (max_lon - min_lon) > 0.5 or (max_lat - min_lat) > 0.5:
            raise ValueError(
                "Bounding box is too large. Maximum span is 0.5 degrees "
                "(~55 km). Please select a smaller area."
            )
        return v



class AnalyzeRequest(AreaRequest):
    """Request body for the /analyze endpoint."""

    amenity: str = Field(
        ...,
        description=(
            f"Amenity type. One of: {', '.join(SUPPORTED_AMENITIES.keys())}"
        ),
        examples=["hospital"],
    )

    @field_validator("amenity")
    @classmethod
    def validate_amenity(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in SUPPORTED_AMENITIES:
            raise ValueError(
                f"Unsupported amenity '{v}'. "
                f"Choose from: {', '.join(SUPPORTED_AMENITIES.keys())}"
            )
        return v


class AnalysisSummary(BaseModel):
    total_residential_buildings: int
    covered_buildings: int
    coverage_pct: float
    amenity_count: int
    amenity_type: str
    amenity_label: str
    walk_minutes: int
    walking_speed_kmh: float


class AnalyzeResponse(BaseModel):
    score: float = Field(..., description="Accessibility score 0–100")
    grade: str = Field(..., description="Letter grade A–F")
    summary: AnalysisSummary
    isochrone_geojson: dict[str, Any]
    amenity_geojson: dict[str, Any]
    residential_geojson: dict[str, Any]
    elapsed_ms: int = Field(..., description="Server-side processing time in milliseconds")
    cached: bool = Field(..., description="True when the OSM data was served from cache")


class AmenityCoverage(BaseModel):
    amenity_type: str
    amenity_label: str
    coverage_pct: float
    covered_buildings: int
    amenity_count: int
    grade: str


class OverviewResponse(BaseModel):
    score: float = Field(
        ..., description="Average share (0-100) of essential amenity types a home can reach"
    )
    grade: str = Field(..., description="Letter grade A-F")
    full_access_pct: float = Field(
        ..., description="Percentage of homes that can reach every amenity type"
    )
    total_residential_buildings: int
    walk_minutes: int
    walking_speed_kmh: float
    amenity_types: list[str] = Field(
        ..., description="Bit i of a building's reached_mask refers to amenity_types[i]"
    )
    per_amenity: list[AmenityCoverage]
    distribution: list[int] = Field(
        ..., description="distribution[k] = number of homes reaching exactly k amenity types"
    )
    amenity_geojson: dict[str, Any]
    residential_geojson: dict[str, Any]
    elapsed_ms: int
    cached: bool


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


def _score_to_grade(score: float) -> str:
    """Convert a numeric coverage score (0–100) to a letter grade.

    Thresholds:
        A ≥ 90 | B ≥ 80 | C ≥ 70 | D ≥ 60 | F < 60

    Note: comparison is against the raw float before rounding, so a score of
    89.95 (which displays as 90.0) still receives a 'B'. This is intentional
    — the grade reflects the actual computed value, not the displayed one.
    """
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


@router.post(
    "",
    response_model=AnalyzeResponse,
    summary="Analyze 15-minute walkability",
    description=(
        "Given a bounding box and amenity type, loads the street network, "
        "amenities and residential buildings for the area from a local "
        "OpenStreetMap PBF extract (cached after the first parse), computes "
        "walking isochrones from each amenity, and returns an accessibility "
        "score: the percentage of residential buildings within walking distance."
    ),
)
async def analyze(request: AnalyzeRequest) -> AnalyzeResponse:
    """Main analysis endpoint.

    Loads the area's OSM data (memory cache → disk cache → PBF parse),
    computes walking isochrones from each amenity, and returns an
    accessibility score.
    """
    min_lon, min_lat, max_lon, max_lat = request.bbox
    bbox = (min_lon, min_lat, max_lon, max_lat)
    t_start = time.perf_counter()
    logger.info(
        "Analysis request: amenity=%s bbox=[%.4f,%.4f,%.4f,%.4f] "
        "walk_minutes=%d speed=%.1f",
        request.amenity, min_lon, min_lat, max_lon, max_lat,
        request.walk_minutes, request.walking_speed_kmh,
    )

    try:
        # Step 1: Fetch OSM data (returns data + cache-hit flag)
        osm_data, cached = await fetch_osm_data(bbox=bbox, amenity=request.amenity)

        # Step 2: Compute accessibility
        result = await compute_accessibility(
            osm_data=osm_data,
            amenity=request.amenity,
            walking_speed_kmh=request.walking_speed_kmh,
            walk_minutes=request.walk_minutes,
            bbox=bbox,
        )

        score = round(result["coverage_pct"], 1)
        grade = _score_to_grade(score)
        elapsed_ms = round((time.perf_counter() - t_start) * 1000)

        logger.info(
            "Analysis complete: score=%.1f grade=%s cached=%s elapsed=%dms",
            score, grade, cached, elapsed_ms,
        )

        return AnalyzeResponse(
            score=score,
            grade=grade,
            summary=AnalysisSummary(
                total_residential_buildings=result["total_residential"],
                covered_buildings=result["covered_residential"],
                coverage_pct=score,
                amenity_count=result["amenity_count"],
                amenity_type=request.amenity,
                amenity_label=SUPPORTED_AMENITIES[request.amenity],
                walk_minutes=request.walk_minutes,
                walking_speed_kmh=request.walking_speed_kmh,
            ),
            isochrone_geojson=result["isochrone_geojson"],
            amenity_geojson=result["amenity_geojson"],
            residential_geojson=result["residential_geojson"],
            elapsed_ms=elapsed_ms,
            cached=cached,
        )

    except RegionNotCoveredError as exc:
        logger.warning("Region not covered: %s", exc)
        raise HTTPException(status_code=404, detail=str(exc))
    except (ValueError, ValidationError) as exc:
        logger.warning("Validation error: %s", exc)
        raise HTTPException(status_code=422, detail=str(exc))
    except FileNotFoundError as exc:
        logger.error("PBF data file missing: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="OSM data file not found on server. Please contact the administrator.",
        )
    except TimeoutError as exc:
        logger.error("PBF extraction timed out: %s", exc)
        raise HTTPException(
            status_code=504,
            detail="Data extraction timed out. Try a smaller bounding box.",
        )
    except Exception as exc:
        logger.exception("Unexpected error during analysis")
        # Details go to the server log, not to the client.
        raise HTTPException(
            status_code=500,
            detail="Analysis failed due to an internal error. Please try again.",
        )


@router.post(
    "/overview",
    response_model=OverviewResponse,
    summary="15-minute city score across all amenity types",
    description=(
        "Scores how many of the essential amenity types (" +
        ", ".join(SUPPORTED_AMENITIES.values()) +
        ") each home can reach within the walk time. Uses the same isochrone "
        "method as /analyze, so each per-amenity coverage equals the "
        "corresponding single-amenity score."
    ),
)
async def overview(request: AreaRequest) -> OverviewResponse:
    min_lon, min_lat, max_lon, max_lat = request.bbox
    bbox = (min_lon, min_lat, max_lon, max_lat)
    t_start = time.perf_counter()
    logger.info(
        "Overview request: bbox=[%.4f,%.4f,%.4f,%.4f] walk_minutes=%d speed=%.1f",
        min_lon, min_lat, max_lon, max_lat, request.walk_minutes, request.walking_speed_kmh,
    )

    try:
        osm_data, cached = await fetch_osm_data_all(bbox=bbox)
        result = await compute_overview(
            osm_data=osm_data,
            walking_speed_kmh=request.walking_speed_kmh,
            walk_minutes=request.walk_minutes,
        )
    except RegionNotCoveredError as exc:
        logger.warning("Region not covered: %s", exc)
        raise HTTPException(status_code=404, detail=str(exc))
    except FileNotFoundError as exc:
        logger.error("PBF data file missing: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="OSM data file not found on server. Please contact the administrator.",
        )
    except Exception:
        logger.exception("Unexpected error during overview analysis")
        raise HTTPException(
            status_code=500,
            detail="Analysis failed due to an internal error. Please try again.",
        )

    score = round(result["score"], 1)
    elapsed_ms = round((time.perf_counter() - t_start) * 1000)
    logger.info("Overview complete: score=%.1f cached=%s elapsed=%dms", score, cached, elapsed_ms)

    return OverviewResponse(
        score=score,
        grade=_score_to_grade(score),
        full_access_pct=round(result["full_access_pct"], 1),
        total_residential_buildings=result["total_residential"],
        walk_minutes=request.walk_minutes,
        walking_speed_kmh=request.walking_speed_kmh,
        amenity_types=result["amenity_types"],
        per_amenity=[
            AmenityCoverage(
                amenity_type=item["amenity_type"],
                amenity_label=SUPPORTED_AMENITIES[item["amenity_type"]],
                coverage_pct=round(item["coverage_pct"], 1),
                covered_buildings=item["covered_buildings"],
                amenity_count=item["amenity_count"],
                grade=_score_to_grade(round(item["coverage_pct"], 1)),
            )
            for item in result["per_amenity"]
        ],
        distribution=result["distribution"],
        amenity_geojson=result["amenity_geojson"],
        residential_geojson=result["residential_geojson"],
        elapsed_ms=elapsed_ms,
        cached=cached,
    )
