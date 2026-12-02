"use client";

import { useState, useCallback, useRef, useEffect } from "react";
import dynamic from "next/dynamic";
import {
  analyzeCity,
  analyzeOverview,
  AnalysisChoice,
  AnalysisResult,
  isAbortError,
} from "@/lib/api";
import { PRESET_CITIES, PresetCity } from "@/lib/utils";
import ControlPanel from "@/components/ControlPanel";
import ScoreCard from "@/components/ScoreCard";
import OverviewCard from "@/components/OverviewCard";
import { AlertTriangle, X } from "lucide-react";

// Dynamically import MapView to avoid SSR issues with mapbox-gl
const MapView = dynamic(() => import("@/components/MapView"), { ssr: false });

// Most recent results, keyed by request. Re-selecting a combination you have
// already analysed is then instant and costs the backend nothing.
const RESULT_CACHE_SIZE = 12;

const LOADING_STEPS = [
  "Loading OpenStreetMap data…",
  "New area — parsing the road network (about a minute, once per area)…",
  "Locating amenities in bounding box…",
  "Finding residential buildings…",
  "Computing 15-minute walk zones…",
  "Calculating coverage score…",
  "Preparing your results…",
];

export default function Home() {
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [loadingStep, setLoadingStep] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [mapCenter, setMapCenter] = useState<[number, number]>(
    PRESET_CITIES[0].center as [number, number]
  );
  const [mapZoom, setMapZoom] = useState(PRESET_CITIES[0].zoom);
  const [showResults, setShowResults] = useState(false);

  // Keep a ref to the loading-step interval so we can clear it if the
  // component unmounts while an analysis is in-flight.
  const stepIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // The in-flight request, so a newer analysis (or unmount) can cancel it.
  const abortRef = useRef<AbortController | null>(null);
  const resultCacheRef = useRef(new Map<string, AnalysisResult>());

  useEffect(() => {
    return () => {
      if (stepIntervalRef.current !== null) {
        clearInterval(stepIntervalRef.current);
      }
      abortRef.current?.abort();
    };
  }, []);

  // NOTE: deps array is intentionally empty — all values used inside are either
  // stable state-setter functions (guaranteed stable by React) or module-level
  // constants, so no re-creation is needed across renders.
  const handleAnalyze = useCallback(
    async ({
      city,
      amenity,
      walkMinutes,
    }: {
      city: PresetCity;
      amenity: AnalysisChoice;
      walkMinutes: number;
    }) => {
      const request = {
        bbox: city.bbox as [number, number, number, number],
        amenity,
        walk_minutes: walkMinutes,
        walking_speed_kmh: 5.0,
      };
      const cacheKey = JSON.stringify(request);

      // Cancel whatever was running before; only the latest request matters.
      abortRef.current?.abort();
      if (stepIntervalRef.current !== null) {
        clearInterval(stepIntervalRef.current);
        stepIntervalRef.current = null;
      }

      setError(null);
      // Fly map to selected city immediately
      setMapCenter(city.center as [number, number]);
      setMapZoom(city.zoom);

      const cache = resultCacheRef.current;
      const hit = cache.get(cacheKey);
      if (hit) {
        cache.delete(cacheKey); // re-insert to mark as most recently used
        cache.set(cacheKey, hit);
        setIsLoading(false);
        setLoadingStep("");
        setResult(hit);
        setShowResults(true);
        return;
      }

      const controller = new AbortController();
      abortRef.current = controller;
      setIsLoading(true);
      setResult(null);
      setShowResults(false);

      // Cycle through progress messages while waiting for the backend
      let stepIndex = 0;
      setLoadingStep(LOADING_STEPS[0]);
      stepIntervalRef.current = setInterval(() => {
        stepIndex = Math.min(stepIndex + 1, LOADING_STEPS.length - 1);
        setLoadingStep(LOADING_STEPS[stepIndex]);
      }, 3000);

      try {
        const { amenity: choice, ...area } = request;
        const data: AnalysisResult =
          choice === "all"
            ? { kind: "overview", data: await analyzeOverview(area, { signal: controller.signal }) }
            : {
                kind: "single",
                data: await analyzeCity({ ...area, amenity: choice }, { signal: controller.signal }),
              };
        cache.set(cacheKey, data);
        if (cache.size > RESULT_CACHE_SIZE) {
          cache.delete(cache.keys().next().value as string);
        }
        setResult(data);
        setShowResults(true);
      } catch (err) {
        if (controller.signal.aborted) return; // superseded — the newer request owns the UI
        const message = isAbortError(err)
          ? "The analysis took too long. Try a smaller area or try again shortly."
          : err instanceof Error
            ? err.message
            : "Analysis failed. Please try again.";
        setError(message);
      } finally {
        // Only the latest request may reset the loading state.
        if (abortRef.current === controller) {
          abortRef.current = null;
          if (stepIntervalRef.current !== null) {
            clearInterval(stepIntervalRef.current);
            stepIntervalRef.current = null;
          }
          setIsLoading(false);
          setLoadingStep("");
        }
      }
    },
    []
  );

  return (
    <main className="flex h-screen w-screen overflow-hidden">
      {/* Left: Control Panel */}
      <ControlPanel
        onAnalyze={handleAnalyze}
        isLoading={isLoading}
        loadingStep={loadingStep}
        hasResult={!!result}
      />

      {/* Right: Map + Results overlay */}
      <div className="flex-1 relative flex flex-col overflow-hidden">
        {/* Error banner */}
        {error && (
          <div
            className="absolute top-4 left-1/2 -translate-x-1/2 z-50 flex items-start gap-2 px-4 py-3 rounded-xl text-sm max-w-md animate-fade-in"
            style={{
              background: "hsl(0 84% 12%)",
              border: "1px solid hsl(0 84% 40%)",
              color: "hsl(0 84% 80%)",
            }}
          >
            <AlertTriangle size={16} className="shrink-0 mt-0.5" />
            <span className="flex-1">{error}</span>
            <button
              onClick={() => setError(null)}
              className="shrink-0 hover:opacity-70 transition-opacity"
            >
              <X size={14} />
            </button>
          </div>
        )}

        {/* Map (fills entire right section) */}
        <MapView result={result} center={mapCenter} zoom={mapZoom} />

        {/* Results slide-up panel */}
        {showResults && result && (
          <div
            className="absolute bottom-0 right-0 overflow-y-auto animate-fade-in"
            style={{
              width: "320px",
              maxHeight: "calc(100vh - 32px)",
              background: "hsl(222 47% 8% / 0.95)",
              borderTop: "1px solid hsl(222 30% 16%)",
              borderLeft: "1px solid hsl(222 30% 16%)",
              borderTopLeftRadius: "16px",
              backdropFilter: "blur(12px)",
              padding: "16px",
            }}
          >
            <button
              onClick={() => setShowResults(false)}
              className="absolute top-3 right-3 p-1 rounded-full transition-opacity hover:opacity-70"
              style={{ color: "hsl(215 20% 50%)" }}
              aria-label="Close results"
            >
              <X size={16} />
            </button>
            {result.kind === "overview" ? (
              <OverviewCard result={result.data} />
            ) : (
              <ScoreCard result={result.data} />
            )}
          </div>
        )}

        {/* Show results button (when hidden) */}
        {result && !showResults && (
          <button
            onClick={() => setShowResults(true)}
            className="absolute bottom-6 right-6 px-4 py-2.5 rounded-full text-sm font-semibold animate-fade-in transition-transform hover:scale-105"
            style={{
              background: "linear-gradient(135deg, hsl(199 89% 42%) 0%, hsl(217 91% 55%) 100%)",
              color: "white",
              boxShadow: "0 4px 20px hsl(199 89% 48% / 0.4)",
            }}
          >
            📊 View Results ({result.data.score.toFixed(0)}/100)
          </button>
        )}
      </div>
    </main>
  );
}
