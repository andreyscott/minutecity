"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import mapboxgl from "mapbox-gl";
// CSS is imported globally in layout.tsx
import { AnalyzeResponse } from "@/lib/api";
import { gradeColor } from "@/lib/utils";

interface MapViewProps {
  result: AnalyzeResponse | null;
  center: [number, number];
  zoom: number;
}

const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN ?? "";

export default function MapView({ result, center, zoom }: MapViewProps) {
  const mapContainer = useRef<HTMLDivElement>(null);
  const map = useRef<mapboxgl.Map | null>(null);
  const activePopup = useRef<mapboxgl.Popup | null>(null);
  // Store named handler references so we can pass them to m.off() correctly.
  // Mapbox GL TS types require the exact function reference, not a layer-name string.
  const clickHandlerRef = useRef<((e: mapboxgl.MapLayerMouseEvent) => void) | null>(null);
  const enterHandlerRef = useRef<(() => void) | null>(null);
  const leaveHandlerRef = useRef<(() => void) | null>(null);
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
    if (!m || !mapReady || !result) return;

    const { isochrone_geojson, amenity_geojson, residential_geojson, grade } = result;
    const color = gradeColor(grade);

    // Remove any open popup from the previous analysis
    activePopup.current?.remove();
    activePopup.current = null;

    // --- Remove existing layers / sources ---
    const layersToRemove = [
      "isochrone-fill",
      "isochrone-outline",
      "residential-covered",
      "residential-uncovered",
      "amenity-circle",
      "amenity-label",
    ];
    const sourcesToRemove = ["isochrone", "residential", "amenity"];

    layersToRemove.forEach((id) => {
      if (m.getLayer(id)) m.removeLayer(id);
    });
    sourcesToRemove.forEach((id) => {
      if (m.getSource(id)) m.removeSource(id);
    });

    // --- Isochrone polygons ---
    m.addSource("isochrone", { type: "geojson", data: isochrone_geojson });
    m.addLayer({
      id: "isochrone-fill",
      type: "fill",
      source: "isochrone",
      paint: {
        "fill-color": color,
        "fill-opacity": 0.15,
      },
    });
    m.addLayer({
      id: "isochrone-outline",
      type: "line",
      source: "isochrone",
      paint: {
        "line-color": color,
        "line-width": 1.5,
        "line-opacity": 0.7,
      },
    });

    // --- Residential buildings ---
    if (residential_geojson.features.length > 0) {
      m.addSource("residential", {
        type: "geojson",
        data: residential_geojson,
      });
      m.addLayer({
        id: "residential-covered",
        type: "fill",
        source: "residential",
        filter: ["==", ["get", "covered"], true],
        paint: {
          "fill-color": color,
          "fill-opacity": 0.35,
          "fill-outline-color": color,
        },
      });
      m.addLayer({
        id: "residential-uncovered",
        type: "fill",
        source: "residential",
        filter: ["==", ["get", "covered"], false],
        paint: {
          "fill-color": "#ef4444",
          "fill-opacity": 0.2,
          "fill-outline-color": "#ef4444",
        },
      });
    }

    // --- Amenity markers ---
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

    // Remove stale event handlers before registering new ones
    if (clickHandlerRef.current) m.off("click", "amenity-circle", clickHandlerRef.current);
    if (enterHandlerRef.current) m.off("mouseenter", "amenity-circle", enterHandlerRef.current);
    if (leaveHandlerRef.current) m.off("mouseleave", "amenity-circle", leaveHandlerRef.current);

    // Define and store named handlers so they can be cleanly removed next render
    clickHandlerRef.current = (e: mapboxgl.MapLayerMouseEvent) => {
      const feature = e.features?.[0];
      if (!feature) return;
      const name = String(feature.properties?.name ?? "Unnamed");
      const coords = (feature.geometry as GeoJSON.Point).coordinates as [number, number];

      // Build the popup with DOM APIs, not setHTML: names come from
      // OpenStreetMap (user-editable), so interpolating them into HTML would
      // let anyone who edits a map feature inject script into this page.
      const content = document.createElement("div");
      content.style.cssText =
        "background:hsl(222 47% 10%);color:hsl(215 25% 92%);padding:8px 10px;border-radius:6px;font-size:12px;font-family:Inter,sans-serif;max-width:160px";
      const title = document.createElement("strong");
      title.textContent = name;
      content.appendChild(title);

      // Remove previous popup before showing a new one
      activePopup.current?.remove();
      activePopup.current = new mapboxgl.Popup({ className: "minutecity-popup", closeButton: true })
        .setLngLat(coords)
        .setDOMContent(content)
        .addTo(m);
    };

    enterHandlerRef.current = () => { m.getCanvas().style.cursor = "pointer"; };
    leaveHandlerRef.current = () => { m.getCanvas().style.cursor = ""; };

    // Popup on amenity click
    m.on("click", "amenity-circle", clickHandlerRef.current);
    m.on("mouseenter", "amenity-circle", enterHandlerRef.current);
    m.on("mouseleave", "amenity-circle", leaveHandlerRef.current);

    // Fit map to isochrone bounds (handles both Polygon and MultiPolygon)
    if (isochrone_geojson.features.length > 0) {
      const bounds = new mapboxgl.LngLatBounds();
      isochrone_geojson.features.forEach((f) => {
        if (f.geometry.type === "Polygon") {
          f.geometry.coordinates[0].forEach(([lng, lat]) =>
            bounds.extend([lng, lat])
          );
        } else if (f.geometry.type === "MultiPolygon") {
          f.geometry.coordinates.forEach((polygon) =>
            polygon[0].forEach(([lng, lat]) => bounds.extend([lng, lat]))
          );
        }
      });
      if (!bounds.isEmpty()) {
        m.fitBounds(bounds, { padding: 60, duration: 1000, maxZoom: 15 });
      }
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
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <div className="w-4 h-0.5 rounded" style={{ background: gradeColor(result.grade) }} />
              <span>15-min walk zone</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded-full" style={{ background: "white", border: `2px solid ${gradeColor(result.grade)}` }} />
              <span>{result.summary.amenity_label}</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded-sm opacity-60" style={{ background: gradeColor(result.grade) }} />
              <span>Covered buildings</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-3 h-3 rounded-sm opacity-60" style={{ background: "#ef4444" }} />
              <span>Not covered</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
