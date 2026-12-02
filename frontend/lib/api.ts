/**
 * Typed API client for the 15-Minute City backend.
 *
 * Improvements over the original:
 *  - `ApiRequestError` carries the HTTP status code for programmatic handling.
 *  - `fetchWithRetry` transparently retries 5xx responses with exponential back-off.
 *  - `checkHealth` returns a boolean (network errors → false).
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ─── AbortSignal helpers ──────────────────────────────────────────────────────
// AbortSignal.timeout() is not available in Safari < 16.4. This helper
// provides an equivalent using AbortController + setTimeout.
function abortSignalTimeout(ms: number): AbortSignal {
  if (typeof AbortSignal !== "undefined" && "timeout" in AbortSignal) {
    return AbortSignal.timeout(ms);
  }
  const controller = new AbortController();
  setTimeout(() => controller.abort(new DOMException("TimeoutError", "TimeoutError")), ms);
  return controller.signal;
}

/** Abort when *either* signal aborts (AbortSignal.any is too new to rely on). */
function anySignal(a: AbortSignal, b?: AbortSignal): AbortSignal {
  if (!b) return a;
  const controller = new AbortController();
  const forward = (s: AbortSignal) => () => controller.abort(s.reason);
  for (const s of [a, b]) {
    if (s.aborted) {
      controller.abort(s.reason);
      break;
    }
    s.addEventListener("abort", forward(s), { once: true });
  }
  return controller.signal;
}

/** True for errors caused by an aborted or timed-out request. */
export function isAbortError(err: unknown): boolean {
  return (
    err instanceof DOMException &&
    (err.name === "AbortError" || err.name === "TimeoutError")
  );
}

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
  /** Server-side processing time in milliseconds. */
  elapsed_ms?: number;
  /** True when the OSM data was served from the in-process cache. */
  cached?: boolean;
}

/** What the user can pick: one amenity type, or all of them at once. */
export type AnalysisChoice = AmenityType | "all";

export type OverviewRequest = Omit<AnalyzeRequest, "amenity">;

export interface AmenityCoverage {
  amenity_type: AmenityType;
  amenity_label: string;
  coverage_pct: number;
  covered_buildings: number;
  amenity_count: number;
  grade: AnalyzeResponse["grade"];
}

export interface OverviewResponse {
  /** Average share (0–100) of the amenity types a home can reach. */
  score: number;
  grade: AnalyzeResponse["grade"];
  /** Percentage of homes that can reach every amenity type. */
  full_access_pct: number;
  total_residential_buildings: number;
  walk_minutes: number;
  walking_speed_kmh: number;
  /** Bit i of a building's `reached_mask` refers to `amenity_types[i]`. */
  amenity_types: AmenityType[];
  per_amenity: AmenityCoverage[];
  /** distribution[k] = number of homes reaching exactly k amenity types. */
  distribution: number[];
  /** Points with an `amenity_type` property. */
  amenity_geojson: GeoJSON.FeatureCollection;
  /** Buildings with `reached` (count) and `reached_mask` (bitmask) properties. */
  residential_geojson: GeoJSON.FeatureCollection;
  elapsed_ms?: number;
  cached?: boolean;
}

/** Either kind of result, tagged so components can tell them apart. */
export type AnalysisResult =
  | { kind: "single"; data: AnalyzeResponse }
  | { kind: "overview"; data: OverviewResponse };

// ─── Error class ──────────────────────────────────────────────────────────────

/** Thrown when the API returns a non-2xx response. */
export class ApiRequestError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: string
  ) {
    super(detail);
    this.name = "ApiRequestError";
  }
}

// ─── Retry helper ─────────────────────────────────────────────────────────────

const MAX_RETRIES = 2;
const BASE_DELAY_MS = 500;

/**
 * Fetch a resource, retrying on 5xx responses with exponential back-off.
 *
 * @param url     - URL to fetch.
 * @param init    - Standard `RequestInit` options.
 * @param retries - Maximum number of retry attempts (default 2).
 * @returns       Resolved `Response` on success.
 * @throws        `ApiRequestError` after all retries are exhausted.
 */
async function fetchWithRetry(
  url: string,
  init: RequestInit,
  retries: number = MAX_RETRIES
): Promise<Response> {
  let delay = BASE_DELAY_MS;

  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetch(url, init);

      // 4xx errors are not retryable — surface immediately. Neither is a 504:
      // the server already spent its whole time budget, so retrying would
      // only make the user wait several times as long for the same failure.
      if (res.ok || res.status < 500 || res.status === 504) {
        return res;
      }

      if (attempt < retries) {
        await new Promise((resolve) => setTimeout(resolve, delay));
        delay *= 2;
      } else {
        return res; // return the final failing response for the caller to handle
      }
    } catch (err) {
      // Network-level errors (e.g. connection refused, DNS failure) are retried
      // just like 5xx responses. Aborts/timeouts are deliberate — never retry.
      // On the last attempt we rethrow.
      if (attempt < retries && !isAbortError(err)) {
        await new Promise((resolve) => setTimeout(resolve, delay));
        delay *= 2;
      } else {
        throw err;
      }
    }
  }

  // TypeScript exhaustiveness — never reached
  throw new ApiRequestError(0, "Unknown fetch error");
}

// ─── Client ───────────────────────────────────────────────────────────────────

/**
 * Run a 15-minute city walkability analysis for the given bounding box.
 *
 * @throws `ApiRequestError` if the server returns a non-2xx status.
 */
export async function analyzeCity(
  req: AnalyzeRequest,
  options: { signal?: AbortSignal } = {}
): Promise<AnalyzeResponse> {
  return postAnalysis<AnalyzeResponse>("/analyze", req, options.signal);
}

/**
 * Score a bounding box across every amenity type at once (the
 * "15-minute city score").
 *
 * @throws `ApiRequestError` if the server returns a non-2xx status.
 */
export async function analyzeOverview(
  req: OverviewRequest,
  options: { signal?: AbortSignal } = {}
): Promise<OverviewResponse> {
  return postAnalysis<OverviewResponse>("/analyze/overview", req, options.signal);
}

async function postAnalysis<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetchWithRetry(
    `${API_BASE}${path}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      // 5 min ceiling — a cold parse of a new area takes ~1 min; cached areas
      // return in about a second. `signal` lets callers cancel.
      signal: anySignal(abortSignalTimeout(300_000), signal),
    }
  );

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}: ${res.statusText}` }));
    throw new ApiRequestError(res.status, err.detail ?? "Analysis failed");
  }

  return res.json() as Promise<T>;
}

/**
 * Ping the backend health endpoint.
 *
 * @returns `true` if the backend is reachable and healthy, `false` otherwise.
 */
export async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/health`, {
      signal: abortSignalTimeout(5_000),
    });
    return res.ok;
  } catch {
    return false;
  }
}
