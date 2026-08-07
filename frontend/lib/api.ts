/**
 * Typed API client for the 15-Minute City backend.
 */

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ─── Types ────────────────────────────────────────────────────────────────────

export type AmenityType =
  | "hospital"
  | "school"
  | "pharmacy"
  | "supermarket"
  | "park"
  | "library";

export interface AnalyzeRequest {
  bbox: [number, number, number, number]; // [minLon, minLat, maxLon, maxLat]
  amenity: AmenityType;
  walking_speed_kmh?: number;
  walk_minutes?: number;
}

export interface AnalysisSummary {
  total_residential_buildings: number;
  covered_buildings: number;
  coverage_pct: number;
  amenity_count: number;
  amenity_type: AmenityType;
  amenity_label: string;
  walk_minutes: number;
  walking_speed_kmh: number;
}

export interface AnalyzeResponse {
  score: number;
  grade: "A" | "B" | "C" | "D" | "F";
  summary: AnalysisSummary;
  isochrone_geojson: GeoJSON.FeatureCollection;
  amenity_geojson: GeoJSON.FeatureCollection;
  residential_geojson: GeoJSON.FeatureCollection;
}

export interface ApiError {
  detail: string;
}

// ─── Client ───────────────────────────────────────────────────────────────────

export async function analyzeCity(
  req: AnalyzeRequest
): Promise<AnalyzeResponse> {
  const res = await fetch(`${API_BASE}/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal: AbortSignal.timeout(180_000), // 3 min timeout
  });

  if (!res.ok) {
    const err: ApiError = await res.json().catch(() => ({
      detail: `HTTP ${res.status}: ${res.statusText}`,
    }));
    throw new Error(err.detail ?? "Analysis failed");
  }

  return res.json();
}

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/health`, {
      signal: AbortSignal.timeout(5_000),
    });
    return res.ok;
  } catch {
    return false;
  }
}
