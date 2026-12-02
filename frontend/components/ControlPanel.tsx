"use client";

import { useState, useEffect, useRef } from "react";
import { AnalysisChoice } from "@/lib/api";
import { PRESET_CITIES, AMENITY_OPTIONS, cn, PresetCity } from "@/lib/utils";
import { MapPin, Zap, Info, ChevronDown } from "lucide-react";

interface ControlPanelProps {
  onAnalyze: (params: {
    city: PresetCity;
    amenity: AnalysisChoice;
    walkMinutes: number;
  }) => void;
  isLoading: boolean;
  loadingStep: string;
  hasResult: boolean;
}

export default function ControlPanel({
  onAnalyze,
  isLoading,
  loadingStep,
  hasResult,
}: ControlPanelProps) {
  const [selectedCity, setSelectedCity] = useState<PresetCity>(PRESET_CITIES[0]);
  const [selectedAmenity, setSelectedAmenity] = useState<AnalysisChoice>("all");
  const [walkMinutes, setWalkMinutes] = useState(15);
  const [cityOpen, setCityOpen] = useState(false);
  const [amenityOpen, setAmenityOpen] = useState(false);

  // Refs for the dropdown wrappers — used to detect outside clicks
  const cityRef = useRef<HTMLDivElement>(null);
  const amenityRef = useRef<HTMLDivElement>(null);

  // Close dropdowns when clicking outside either one
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (cityRef.current && !cityRef.current.contains(e.target as Node)) {
        setCityOpen(false);
      }
      if (amenityRef.current && !amenityRef.current.contains(e.target as Node)) {
        setAmenityOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const selectedAmenityLabel =
    AMENITY_OPTIONS.find((a) => a.value === selectedAmenity)?.label ?? "Select";

  const handleSubmit = () => {
    if (isLoading) return;
    onAnalyze({ city: selectedCity, amenity: selectedAmenity, walkMinutes });
  };

  return (
    <aside
      className="flex flex-col h-full overflow-y-auto"
      style={{
        width: "340px",
        minWidth: "340px",
        background: "hsl(222 47% 8%)",
        borderRight: "1px solid hsl(222 30% 14%)",
      }}
    >
      {/* Header */}
      <div
        className="px-5 py-4 shrink-0"
        style={{
          background: "linear-gradient(180deg, hsl(222 47% 10%) 0%, hsl(222 47% 8%) 100%)",
          borderBottom: "1px solid hsl(222 30% 14%)",
        }}
      >
        <div className="flex items-center gap-2 mb-1">
          <div
            className="w-7 h-7 rounded-lg flex items-center justify-center text-sm"
            style={{ background: "hsl(199 89% 48% / 0.15)", border: "1px solid hsl(199 89% 48% / 0.3)" }}
          >
            🏙️
          </div>
          <h1 className="font-bold text-base" style={{ color: "hsl(215 25% 92%)" }}>
            15-Minute City
          </h1>
        </div>
        <p className="text-xs leading-relaxed" style={{ color: "hsl(215 20% 52%)" }}>
          Analyze how many residents can walk to essential services in 15 minutes.
        </p>
      </div>

      {/* Form */}
      <div className="flex-1 px-5 py-4 space-y-5">

        {/* City selector */}
        <div>
          <label className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider mb-2"
            style={{ color: "hsl(215 20% 55%)" }}>
            <MapPin size={12} />
            City
          </label>
          <div className="relative" ref={cityRef}>
            <button
              id="city-selector"
              onClick={() => { setCityOpen(!cityOpen); setAmenityOpen(false); }}
              onKeyDown={(e) => { if (e.key === "Escape") setCityOpen(false); }}
              aria-expanded={cityOpen}
              aria-haspopup="listbox"
              className="w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm text-left transition-all"
              style={{
                background: "hsl(222 47% 11%)",
                border: "1px solid hsl(222 30% 18%)",
                color: "hsl(215 25% 88%)",
              }}
            >
              <span className="flex items-center gap-2">
                <span>📍</span>
                <span>{selectedCity.name}</span>
              </span>
              <ChevronDown
                size={14}
                style={{
                  color: "hsl(215 20% 50%)",
                  transform: cityOpen ? "rotate(180deg)" : "rotate(0)",
                  transition: "transform 0.2s",
                }}
              />
            </button>
            {cityOpen && (
              <div
                className="absolute z-50 w-full mt-1 rounded-lg overflow-hidden py-1"
                style={{
                  background: "hsl(222 47% 11%)",
                  border: "1px solid hsl(222 30% 20%)",
                  boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
                }}
              >
                {PRESET_CITIES.map((city) => (
                  <button
                    key={city.name}
                    id={`city-${city.name.replace(/[^a-z]/gi, "-").toLowerCase()}`}
                    onClick={() => { setSelectedCity(city); setCityOpen(false); }}
                    className={cn(
                      "w-full text-left px-3 py-2 text-sm transition-colors",
                      selectedCity.name === city.name
                        ? "font-semibold"
                        : "hover:opacity-80"
                    )}
                    style={{
                      color: selectedCity.name === city.name
                        ? "hsl(199 89% 48%)"
                        : "hsl(215 25% 80%)",
                      background: selectedCity.name === city.name
                        ? "hsl(199 89% 48% / 0.1)"
                        : "transparent",
                    }}
                  >
                    {city.name}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Amenity selector */}
        <div>
          <label className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider mb-2"
            style={{ color: "hsl(215 20% 55%)" }}>
            <Zap size={12} />
            Amenity Type
          </label>
          <div className="relative" ref={amenityRef}>
            <button
              id="amenity-selector"
              onClick={() => { setAmenityOpen(!amenityOpen); setCityOpen(false); }}
              onKeyDown={(e) => { if (e.key === "Escape") setAmenityOpen(false); }}
              aria-expanded={amenityOpen}
              aria-haspopup="listbox"
              className="w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm text-left transition-all"
              style={{
                background: "hsl(222 47% 11%)",
                border: "1px solid hsl(222 30% 18%)",
                color: "hsl(215 25% 88%)",
              }}
            >
              <span>{selectedAmenityLabel}</span>
              <ChevronDown
                size={14}
                style={{
                  color: "hsl(215 20% 50%)",
                  transform: amenityOpen ? "rotate(180deg)" : "rotate(0)",
                  transition: "transform 0.2s",
                }}
              />
            </button>
            {amenityOpen && (
              <div
                className="absolute z-50 w-full mt-1 rounded-lg overflow-hidden py-1"
                style={{
                  background: "hsl(222 47% 11%)",
                  border: "1px solid hsl(222 30% 20%)",
                  boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
                }}
              >
                {AMENITY_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    id={`amenity-${option.value}`}
                    onClick={() => {
                      setSelectedAmenity(option.value as AnalysisChoice);
                      setAmenityOpen(false);
                    }}
                    className="w-full text-left px-3 py-2.5 transition-colors"
                    style={{
                      background: selectedAmenity === option.value
                        ? "hsl(199 89% 48% / 0.1)"
                        : "transparent",
                    }}
                  >
                    <p className="text-sm font-medium"
                      style={{
                        color: selectedAmenity === option.value
                          ? "hsl(199 89% 48%)"
                          : "hsl(215 25% 88%)",
                      }}>
                      {option.label}
                    </p>
                    <p className="text-xs mt-0.5" style={{ color: "hsl(215 20% 50%)" }}>
                      {option.description}
                    </p>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Walk time slider */}
        <div>
          <label className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider mb-3"
            style={{ color: "hsl(215 20% 55%)" }}>
            <span>Walk Time Limit</span>
            <span
              className="text-sm font-bold normal-case tracking-normal"
              style={{ color: "hsl(199 89% 48%)" }}
            >
              {walkMinutes} min
            </span>
          </label>
          <input
            id="walk-time-slider"
            type="range"
            min={5}
            max={30}
            step={5}
            value={walkMinutes}
            onChange={(e) => setWalkMinutes(Number(e.target.value))}
            className="w-full accent-sky-400"
            style={{ accentColor: "hsl(199 89% 48%)" }}
          />
          <div className="flex justify-between text-xs mt-1" style={{ color: "hsl(215 20% 40%)" }}>
            <span>5 min</span>
            <span>30 min</span>
          </div>
        </div>

        <div
          className="rounded-lg p-3 flex gap-2"
          style={{
            background: "hsl(199 89% 48% / 0.08)",
            border: "1px solid hsl(199 89% 48% / 0.2)",
          }}
        >
          <Info size={14} className="shrink-0 mt-0.5" style={{ color: "hsl(199 89% 48%)" }} />
          <p className="text-xs leading-relaxed" style={{ color: "hsl(215 25% 70%)" }}>
            {selectedAmenity === "all" ? (
              <>
                The score shows how many of the six essentials the average home can reach within a{" "}
                <strong style={{ color: "hsl(215 25% 88%)" }}>{walkMinutes}-minute walk</strong>.
                {" "}100 means every home reaches all of them.
              </>
            ) : (
              <>
                The score shows what percentage of residential buildings fall within a{" "}
                <strong style={{ color: "hsl(215 25% 88%)" }}>{walkMinutes}-minute walk</strong>{" "}
                of any {AMENITY_OPTIONS.find(a => a.value === selectedAmenity)?.label.split(" ")[1]?.toLowerCase() ?? "amenity"}.
              </>
            )}
            {" "}Data comes from OpenStreetMap.
          </p>
        </div>

        {/* First-parse latency notice */}
        <div
          className="rounded-lg p-3 flex gap-2"
          style={{
            background: "hsl(38 92% 50% / 0.08)",
            border: "1px solid hsl(38 92% 50% / 0.25)",
          }}
        >
          <Info size={14} className="shrink-0 mt-0.5" style={{ color: "hsl(38 92% 50%)" }} />
          <p className="text-xs leading-relaxed" style={{ color: "hsl(215 25% 70%)" }}>
            <strong style={{ color: "hsl(38 92% 70%)" }}>A brand-new area can take about a minute</strong> while its OpenStreetMap data is parsed.
            {" "}After that, every amenity type and walk time for that city is near-instant ⚡
          </p>
        </div>

        {/* Analyze button */}
        <button
          id="analyze-btn"
          onClick={handleSubmit}
          disabled={isLoading}
          className="w-full py-3 rounded-xl font-semibold text-sm transition-all duration-200"
          style={{
            background: isLoading
              ? "hsl(222 47% 14%)"
              : "linear-gradient(135deg, hsl(199 89% 42%) 0%, hsl(217 91% 55%) 100%)",
            color: isLoading ? "hsl(215 20% 45%)" : "white",
            cursor: isLoading ? "not-allowed" : "pointer",
            boxShadow: isLoading ? "none" : "0 4px 16px hsl(199 89% 48% / 0.3)",
          }}
        >
          {isLoading ? (
            <span className="flex items-center justify-center gap-2">
              <svg className="spinner w-4 h-4" viewBox="0 0 24 24" fill="none">
                <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" strokeDasharray="30 60" />
              </svg>
              Analyzing…
            </span>
          ) : (
            `Analyze ${selectedCity.name.split(",")[0]}`
          )}
        </button>

        {/* Loading steps */}
        {isLoading && loadingStep && (
          <div
            className="rounded-lg p-3 animate-fade-in"
            style={{
              background: "hsl(222 47% 11%)",
              border: "1px solid hsl(222 30% 18%)",
            }}
          >
            <p className="text-xs" style={{ color: "hsl(215 20% 55%)" }}>
              <span className="inline-block w-1.5 h-1.5 rounded-full mr-2 animate-pulse"
                style={{ background: "hsl(199 89% 48%)", verticalAlign: "middle" }} />
              {loadingStep}
            </p>
          </div>
        )}
      </div>

      {/* Footer */}
      <div
        className="px-5 py-3 shrink-0"
        style={{ borderTop: "1px solid hsl(222 30% 14%)" }}
      >
        <p className="text-xs text-center" style={{ color: "hsl(215 20% 35%)" }}>
          Map&lt;&gt;Kathon 2026 · Powered by{" "}
          <a
            href="https://www.openstreetmap.org"
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: "hsl(199 89% 48%)" }}
            className="hover:underline"
          >
            OpenStreetMap
          </a>
        </p>
      </div>
    </aside>
  );
}
