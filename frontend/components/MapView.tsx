"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import mapboxgl from "mapbox-gl";
// CSS is imported globally in layout.tsx
import { AnalysisResult, AnalyzeResponse, OverviewResponse } from "@/lib/api";
import { AMENITY_META, gradeColor, missingTypes, reachColor } from "@/lib/utils";

interface MapViewProps {
  result: AnalysisResult | null;
  center: [number, number];
  zoom: number;
}

const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN ?? "";

const LAYERS = [
  "isochrone-fill",
  "isochrone-outline",
  "residential-covered",
  "residential-uncovered",
  "residential-reach",
  "amenity-circle",
  "amenity-label",
];
const SOURCES = ["isochrone", "residential", "amenity"];

type LayerHandler = {
  event: "click" | "mouseenter" | "mouseleave";
  layer: string;
  fn: (e: mapboxgl.MapLayerMouseEvent) => void;
};

/** Popup body built with DOM APIs: names come from OpenStreetMap (user-editable),
 *  so they must never be interpolated into HTML. */
function popupContent(title: string, lines: string[] = []): HTMLElement {
  const box = document.createElement("div");
  box.style.cssText =
    "background:hsl(222 47% 10%);color:hsl(215 25% 92%);padding:8px 10px;border-radius:6px;font-size:12px;font-family:Inter,sans-serif;max-width:200px";
  const strong = document.createElement("strong");
  strong.textContent = title;
  box.appendChild(strong);
  for (const line of lines) {
    const p = document.createElement("div");
    p.style.cssText = "margin-top:4px;color:hsl(215 20% 70%)";
    p.textContent = line;
    box.appendChild(p);
  }
  return box;
}

/** Extend bounds with every coordinate in a GeoJSON geometry. */
function extendBounds(bounds: mapboxgl.LngLatBounds, geometry: GeoJSON.Geometry) {
  const visit = (coords: unknown): void => {
    if (Array.isArray(coords) && typeof coords[0] === "number") {
      bounds.extend([coords[0] as number, coords[1] as number]);
    } else if (Array.isArray(coords)) {
      coords.forEach(visit);
    }
  };
  if ("coordinates" in geometry) visit(geometry.coordinates);
}

export default function MapView({ result, center, zoom }: MapViewProps) {
  const mapContainer = useRef<HTMLDivElement>(null);
  const map = useRef<mapboxgl.Map | null>(null);
  const activePopup = useRef<mapboxgl.Popup | null>(null);
  // Registered layer handlers, so they can be removed with the exact same
  // function reference before the next render.
  const handlersRef = useRef<LayerHandler[]>([]);
  const [mapReady, setMapReady] = useState(false);

  // Initialize map
  useEffect(() => {
    if (!mapContainer.current || map.current) return;
    if (!MAPBOX_TOKEN) {
      console.error("NEXT_PUBLIC_MAPBOX_TOKEN is not set");
      return;
    }

    mapboxgl.accessToken = MAPBOX_TOKEN;

    map.current = new mapboxgl.Map({
      container: mapContainer.current,
      style: "mapbox://styles/mapbox/dark-v11",
      center,
      zoom,
      attributionControl: true,
      logoPosition: "bottom-left",
    });

    map.current.addControl(new mapboxgl.NavigationControl(), "top-right");
    map.current.addControl(new mapboxgl.ScaleControl(), "bottom-right");

    map.current.on("load", () => {
      setMapReady(true);
    });

    return () => {
      map.current?.remove();
      map.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Fly to new city on center/zoom change
  useEffect(() => {
    if (!map.current || !mapReady) return;
    map.current.flyTo({ center, zoom, duration: 1200, essential: true });
  }, [center, zoom, mapReady]);

  // Render analysis results as map layers
  const renderLayers = useCallback(() => {
    const m = map.current;
    if (!m || !mapReady) return;

    // --- Clear the previous analysis ---
    activePopup.current?.remove();
    activePopup.current = null;
    for (const h of handlersRef.current) m.off(h.event, h.layer, h.fn);
    handlersRef.current = [];
    LAYERS.forEach((id) => m.getLayer(id) && m.removeLayer(id));
    SOURCES.forEach((id) => m.getSource(id) && m.removeSource(id));
    if (!result) return;

    const on = (event: LayerHandler["event"], layer: string, fn: LayerHandler["fn"]) => {
      m.on(event, layer, fn);
      handlersRef.current.push({ event, layer, fn });
    };
    const showPopup = (lngLat: mapboxgl.LngLatLike, title: string, lines?: string[]) => {
      activePopup.current?.remove();
      activePopup.current = new mapboxgl.Popup({ className: "minutecity-popup", closeButton: true })
        .setLngLat(lngLat)
        .setDOMContent(popupContent(title, lines))
        .addTo(m);
    };
    const pointerOn = (layer: string) => {
      on("mouseenter", layer, () => { m.getCanvas().style.cursor = "pointer"; });
      on("mouseleave", layer, () => { m.getCanvas().style.cursor = ""; });
    };

    const bounds =
      result.kind === "overview"
        ? addOverviewLayers(m, result.data, on, showPopup)
        : addSingleLayers(m, result.data, on, showPopup);
    pointerOn("amenity-circle");

    if (!bounds.isEmpty()) {
      m.fitBounds(bounds, { padding: 60, duration: 1000, maxZoom: 15 });
    }
  }, [result, mapReady]);

  useEffect(() => {
    renderLayers();
  }, [renderLayers]);

  return (
    <div className="relative flex-1 h-full">
      <div ref={mapContainer} className="w-full h-full" id="map-container" aria-label="Walkability analysis map" />

      {/* No token warning */}
      {!MAPBOX_TOKEN && (
        <div
          className="absolute inset-0 flex items-center justify-center"
          style={{ background: "hsl(222 47% 8%)" }}
        >
          <div
            className="text-center p-6 rounded-xl max-w-sm"
            style={{
              background: "hsl(222 47% 11%)",
              border: "1px solid hsl(0 84% 60% / 0.4)",
            }}
          >
            <p className="text-2xl mb-3">🔑</p>
            <p className="font-semibold text-sm mb-1" style={{ color: "hsl(215 25% 92%)" }}>
              Mapbox token missing
            </p>
            <p className="text-xs" style={{ color: "hsl(215 20% 55%)" }}>
              Add{" "}
              <code
                className="px-1 py-0.5 rounded text-xs"
                style={{ background: "hsl(222 47% 16%)", color: "hsl(199 89% 60%)" }}
              >
                NEXT_PUBLIC_MAPBOX_TOKEN
              </code>{" "}
              to <code className="text-xs" style={{ color: "hsl(199 89% 60%)" }}>frontend/.env.local</code>
            </p>
          </div>
        </div>
      )}

      {/* Empty state overlay */}
      {MAPBOX_TOKEN && !result && (
        <div
          className="absolute bottom-8 left-1/2 -translate-x-1/2 px-4 py-2.5 rounded-full text-sm pointer-events-none"
          style={{
            background: "rgba(0,0,0,0.6)",
            color: "hsl(215 25% 80%)",
            backdropFilter: "blur(8px)",
            border: "1px solid hsl(222 30% 25%)",
          }}
        >
          Select a city and amenity, then click <strong>Analyze</strong>
        </div>
      )}

      {/* Legend */}
      {result && (
        <div
          className="absolute top-3 left-3 rounded-xl p-3 text-xs animate-fade-in"
          style={{
            background: "rgba(10,14,26,0.85)",
            border: "1px solid hsl(222 30% 20%)",
            backdropFilter: "blur(8px)",
            color: "hsl(215 25% 80%)",
          }}
        >
          <p className="font-semibold mb-2 text-xs uppercase tracking-wider"
            style={{ color: "hsl(215 20% 50%)" }}>
            Legend
          </p>
          {result.kind === "overview" ? (
            <OverviewLegend data={result.data} />
          ) : (
            <SingleLegend data={result.data} />
          )}
        </div>
      )}
    </div>
  );
}

// ─── Layer builders ───────────────────────────────────────────────────────────

type On = (event: LayerHandler["event"], layer: string, fn: LayerHandler["fn"]) => void;
type ShowPopup = (lngLat: mapboxgl.LngLatLike, title: string, lines?: string[]) => void;

function addSingleLayers(
  m: mapboxgl.Map,
  data: AnalyzeResponse,
  on: On,
  showPopup: ShowPopup
): mapboxgl.LngLatBounds {
  const { isochrone_geojson, amenity_geojson, residential_geojson, grade } = data;
  const color = gradeColor(grade);

  m.addSource("isochrone", { type: "geojson", data: isochrone_geojson });
  m.addLayer({
    id: "isochrone-fill",
    type: "fill",
    source: "isochrone",
    paint: { "fill-color": color, "fill-opacity": 0.15 },
  });
  m.addLayer({
    id: "isochrone-outline",
    type: "line",
    source: "isochrone",
    paint: { "line-color": color, "line-width": 1.5, "line-opacity": 0.7 },
  });

  if (residential_geojson.features.length > 0) {
    m.addSource("residential", { type: "geojson", data: residential_geojson });
    m.addLayer({
      id: "residential-covered",
      type: "fill",
      source: "residential",
      filter: ["==", ["get", "covered"], true],
      paint: { "fill-color": color, "fill-opacity": 0.35, "fill-outline-color": color },
    });
    m.addLayer({
      id: "residential-uncovered",
      type: "fill",
      source: "residential",
      filter: ["==", ["get", "covered"], false],
      paint: { "fill-color": "#ef4444", "fill-opacity": 0.2, "fill-outline-color": "#ef4444" },
    });
  }

  m.addSource("amenity", { type: "geojson", data: amenity_geojson });
  m.addLayer({
    id: "amenity-circle",
    type: "circle",
    source: "amenity",
    paint: {
      "circle-radius": 7,
      "circle-color": "#ffffff",
      "circle-stroke-color": color,
      "circle-stroke-width": 2.5,
      "circle-opacity": 0.95,
    },
  });
  m.addLayer({
    id: "amenity-label",
    type: "symbol",
    source: "amenity",
    layout: {
      "text-field": ["get", "name"],
      "text-font": ["DIN Pro Medium", "Arial Unicode MS Bold"],
      "text-size": 10,
      "text-offset": [0, 1.4],
      "text-anchor": "top",
      "text-optional": true,
    },
    paint: {
      "text-color": "#ffffff",
      "text-halo-color": "rgba(0,0,0,0.7)",
      "text-halo-width": 1.5,
    },
  });

  on("click", "amenity-circle", (e) => {
    const feature = e.features?.[0];
    if (!feature) return;
    const coords = (feature.geometry as GeoJSON.Point).coordinates as [number, number];
    showPopup(coords, String(feature.properties?.name ?? "Unnamed"));
  });

  // Fit to the walk zones (the area the score is about).
  const bounds = new mapboxgl.LngLatBounds();
  isochrone_geojson.features.forEach((f) => extendBounds(bounds, f.geometry));
  return bounds;
}

function addOverviewLayers(
  m: mapboxgl.Map,
  data: OverviewResponse,
  on: On,
  showPopup: ShowPopup
): mapboxgl.LngLatBounds {
  const { amenity_geojson, residential_geojson, amenity_types } = data;
  const n = amenity_types.length;

  // Buildings: red (reaches none) → green (reaches every essential).
  const reachRamp: unknown[] = ["match", ["get", "reached"]];
  for (let k = 0; k <= n; k++) reachRamp.push(k, reachColor(k, n));
  reachRamp.push(reachColor(0, n));

  if (residential_geojson.features.length > 0) {
    m.addSource("residential", { type: "geojson", data: residential_geojson });
    m.addLayer({
      id: "residential-reach",
      type: "fill",
      source: "residential",
      paint: {
        "fill-color": reachRamp as mapboxgl.ExpressionSpecification,
        "fill-opacity": 0.55,
        "fill-outline-color": reachRamp as mapboxgl.ExpressionSpecification,
      },
    });
    on("click", "residential-reach", (e) => {
      const props = e.features?.[0]?.properties;
      if (!props) return;
      const reached = Number(props.reached ?? 0);
      const missing = missingTypes(Number(props.reached_mask ?? 0), amenity_types).map(
        (t) => AMENITY_META[t]?.short.toLowerCase() ?? t
      );
      showPopup(
        e.lngLat,
        `Reaches ${reached} of ${n} essentials`,
        missing.length ? [`Missing: ${missing.join(", ")}`] : ["Everything within walking distance"]
      );
    });
  }

  // Amenities: one colour per type.
  const typeColor: unknown[] = ["match", ["get", "amenity_type"]];
  for (const t of amenity_types) typeColor.push(t, AMENITY_META[t]?.color ?? "#ffffff");
  typeColor.push("#ffffff");

  m.addSource("amenity", { type: "geojson", data: amenity_geojson });
  m.addLayer({
    id: "amenity-circle",
    type: "circle",
    source: "amenity",
    paint: {
      "circle-radius": 5.5,
      "circle-color": typeColor as mapboxgl.ExpressionSpecification,
      "circle-stroke-color": "#0b1020",
      "circle-stroke-width": 1.5,
      "circle-opacity": 0.95,
    },
  });
  on("click", "amenity-circle", (e) => {
    const feature = e.features?.[0];
    if (!feature) return;
    const coords = (feature.geometry as GeoJSON.Point).coordinates as [number, number];
    const type = String(feature.properties?.amenity_type ?? "");
    const meta = AMENITY_META[type];
    showPopup(
      coords,
      String(feature.properties?.name ?? "Unnamed"),
      meta ? [`${meta.icon} ${meta.short}`] : []
    );
  });

  // Fit to the buildings and amenities that were scored.
  const bounds = new mapboxgl.LngLatBounds();
  residential_geojson.features.forEach((f) => extendBounds(bounds, f.geometry));
  amenity_geojson.features.forEach((f) => extendBounds(bounds, f.geometry));
  return bounds;
}

// ─── Legends ──────────────────────────────────────────────────────────────────

function SingleLegend({ data }: { data: AnalyzeResponse }) {
  const color = gradeColor(data.grade);
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2">
        <div className="w-4 h-0.5 rounded" style={{ background: color }} />
        <span>{data.summary.walk_minutes}-min walk zone</span>
      </div>
      <div className="flex items-center gap-2">
        <div className="w-3 h-3 rounded-full" style={{ background: "white", border: `2px solid ${color}` }} />
        <span>{data.summary.amenity_label}</span>
      </div>
      <div className="flex items-center gap-2">
        <div className="w-3 h-3 rounded-sm opacity-60" style={{ background: color }} />
        <span>Covered buildings</span>
      </div>
      <div className="flex items-center gap-2">
        <div className="w-3 h-3 rounded-sm opacity-60" style={{ background: "#ef4444" }} />
        <span>Not covered</span>
      </div>
    </div>
  );
}

function OverviewLegend({ data }: { data: OverviewResponse }) {
  const n = data.amenity_types.length;
  return (
    <div className="space-y-2">
      <div>
        <p className="mb-1" style={{ color: "hsl(215 20% 60%)" }}>
          Essentials within {data.walk_minutes} min
        </p>
        <div className="flex items-center gap-1">
          <span>0</span>
          <div className="flex">
            {Array.from({ length: n + 1 }, (_, k) => (
              <div key={k} className="w-3.5 h-2.5" style={{ background: reachColor(k, n), opacity: 0.8 }} />
            ))}
          </div>
          <span>{n}</span>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1">
        {data.amenity_types.map((t) => (
          <div key={t} className="flex items-center gap-1.5">
            <div className="w-2.5 h-2.5 rounded-full" style={{ background: AMENITY_META[t]?.color }} />
            <span>{AMENITY_META[t]?.short ?? t}</span>
          </div>
        ))}
      </div>
      <p style={{ color: "hsl(215 20% 50%)" }}>Click a building for details</p>
    </div>
  );
}
