/**
 * Unit tests for lib/api.ts
 *
 * Uses Jest's global `fetch` mock (jsdom environment). No real network calls
 * are made. Tests cover:
 *   - Successful analyzeCity response parsing
 *   - ApiRequestError thrown on 4xx/5xx
 *   - fetchWithRetry back-off on 5xx (retries and eventually succeeds)
 *   - checkHealth returning true/false
 */

import {
  analyzeCity,
  analyzeOverview,
  checkHealth,
  ApiRequestError,
  AnalyzeRequest,
} from "../lib/api";

// ─── Helpers ──────────────────────────────────────────────────────────────────

const VALID_REQUEST: AnalyzeRequest = {
  bbox: [-0.1126, 51.5027, -0.0926, 51.5227],
  amenity: "hospital",
  walk_minutes: 15,
  walking_speed_kmh: 5.0,
};

const MOCK_RESPONSE = {
  score: 72.5,
  grade: "C",
  summary: {
    total_residential_buildings: 50,
    covered_buildings: 36,
    coverage_pct: 72.5,
    amenity_count: 2,
    amenity_type: "hospital",
    amenity_label: "Hospitals",
    walk_minutes: 15,
    walking_speed_kmh: 5.0,
  },
  isochrone_geojson: { type: "FeatureCollection", features: [] },
  amenity_geojson: { type: "FeatureCollection", features: [] },
  residential_geojson: { type: "FeatureCollection", features: [] },
};

/** Build a mock Response object. */
function mockResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    json: () => Promise.resolve(body),
    headers: new Headers(),
  } as unknown as Response;
}

// ─── Setup ────────────────────────────────────────────────────────────────────

beforeEach(() => {
  jest.resetAllMocks();
  global.fetch = jest.fn();
});

// ─── analyzeCity — success ────────────────────────────────────────────────────

describe("analyzeCity", () => {
  it("returns a parsed AnalyzeResponse on 200", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse(MOCK_RESPONSE, 200));

    const result = await analyzeCity(VALID_REQUEST);

    expect(result.score).toBe(72.5);
    expect(result.grade).toBe("C");
    expect(result.summary.amenity_type).toBe("hospital");
    expect(result.isochrone_geojson.type).toBe("FeatureCollection");
  });

  it("throws ApiRequestError with correct status on 422", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      mockResponse({ detail: "Bounding box is too large." }, 422)
    );

    await expect(analyzeCity(VALID_REQUEST)).rejects.toMatchObject({
      name: "ApiRequestError",
      status: 422,
      message: "Bounding box is too large.",
    });
  });

  it("throws ApiRequestError with correct status on 404", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      mockResponse({ detail: "Not found" }, 404)
    );

    await expect(analyzeCity(VALID_REQUEST)).rejects.toBeInstanceOf(ApiRequestError);
  });

  it("retries on 503 and succeeds on second attempt", async () => {
    (global.fetch as jest.Mock)
      .mockResolvedValueOnce(mockResponse({ detail: "Service unavailable" }, 503))
      .mockResolvedValueOnce(mockResponse(MOCK_RESPONSE, 200));

    const result = await analyzeCity(VALID_REQUEST);
    expect(result.score).toBe(72.5);
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it("throws ApiRequestError after all retries on persistent 500", async () => {
    // MAX_RETRIES = 2 → total 3 attempts
    (global.fetch as jest.Mock)
      .mockResolvedValueOnce(mockResponse({ detail: "Internal error" }, 500))
      .mockResolvedValueOnce(mockResponse({ detail: "Internal error" }, 500))
      .mockResolvedValueOnce(mockResponse({ detail: "Internal error" }, 500));

    await expect(analyzeCity(VALID_REQUEST)).rejects.toBeInstanceOf(ApiRequestError);
    expect(global.fetch).toHaveBeenCalledTimes(3);
  });

  it("does not retry a 504 gateway timeout", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      mockResponse({ detail: "Data extraction timed out." }, 504)
    );

    await expect(analyzeCity(VALID_REQUEST)).rejects.toMatchObject({ status: 504 });
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it("does not retry when the caller aborts", async () => {
    (global.fetch as jest.Mock).mockRejectedValueOnce(
      new DOMException("The operation was aborted.", "AbortError")
    );
    const controller = new AbortController();
    controller.abort();

    await expect(
      analyzeCity(VALID_REQUEST, { signal: controller.signal })
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it("sends the correct Content-Type header", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse(MOCK_RESPONSE, 200));

    await analyzeCity(VALID_REQUEST);

    const [, init] = (global.fetch as jest.Mock).mock.calls[0];
    expect((init as RequestInit).headers).toMatchObject({
      "Content-Type": "application/json",
    });
  });

  it("sends the request body as JSON", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse(MOCK_RESPONSE, 200));

    await analyzeCity(VALID_REQUEST);

    const [, init] = (global.fetch as jest.Mock).mock.calls[0];
    expect(JSON.parse((init as RequestInit).body as string)).toMatchObject({
      amenity: "hospital",
      walk_minutes: 15,
    });
  });
});

// ─── checkHealth ──────────────────────────────────────────────────────────────

describe("checkHealth", () => {
  it("returns true when the health endpoint responds with 200", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse({ status: "ok" }, 200));

    const healthy = await checkHealth();
    expect(healthy).toBe(true);
  });

  it("returns false when fetch throws a network error", async () => {
    (global.fetch as jest.Mock).mockRejectedValueOnce(new TypeError("Network error"));

    const healthy = await checkHealth();
    expect(healthy).toBe(false);
  });

  it("returns false when the health endpoint responds with 500", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse({}, 500));

    const healthy = await checkHealth();
    expect(healthy).toBe(false);
  });
});

// ─── ApiRequestError ─────────────────────────────────────────────────────────

describe("ApiRequestError", () => {
  it("carries the status code and detail message", () => {
    const err = new ApiRequestError(404, "Resource not found");
    expect(err.status).toBe(404);
    expect(err.message).toBe("Resource not found");
    expect(err.name).toBe("ApiRequestError");
    expect(err).toBeInstanceOf(Error);
  });
});

// ─── analyzeOverview ──────────────────────────────────────────────────────────

const OVERVIEW_REQUEST = {
  bbox: VALID_REQUEST.bbox,
  walk_minutes: VALID_REQUEST.walk_minutes,
  walking_speed_kmh: VALID_REQUEST.walking_speed_kmh,
};

describe("analyzeOverview", () => {
  it("posts to /analyze/overview without an amenity field", async () => {
    const overview = { score: 27.1, grade: "F", amenity_types: ["hospital"] };
    (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse(overview, 200));

    const result = await analyzeOverview(OVERVIEW_REQUEST);

    expect(result).toEqual(overview);
    const [url, init] = (global.fetch as jest.Mock).mock.calls[0];
    expect(url).toMatch(/\/analyze\/overview$/);
    expect(JSON.parse(init.body)).not.toHaveProperty("amenity");
  });

  it("throws ApiRequestError on 404 for an uncovered region", async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(
      mockResponse({ detail: "No OpenStreetMap data is loaded for this area." }, 404)
    );

    await expect(analyzeOverview(OVERVIEW_REQUEST)).rejects.toMatchObject({ status: 404 });
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });
});
