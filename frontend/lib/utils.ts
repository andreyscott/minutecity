import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Preset cities with bounding boxes [minLon, minLat, maxLon, maxLat] */
export const PRESET_CITIES = [
  {
    name: "London, UK",
    bbox: [-0.1126, 51.5027, -0.0926, 51.5227] as [
      number,
      number,
      number,
      number
    ],
    center: [-0.1026, 51.5127] as [number, number],
    zoom: 13,
  },
  {
    name: "New York, USA",
    bbox: [-74.025, 40.695, -73.925, 40.775] as [
      number,
      number,
      number,
      number
    ],
    center: [-73.975, 40.735] as [number, number],
    zoom: 13,
  },
  {
    name: "Lagos, Nigeria",
    bbox: [3.355, 6.43, 3.455, 6.51] as [number, number, number, number],
    center: [3.405, 6.47] as [number, number],
    zoom: 13,
  },
  {
    name: "Singapore",
    bbox: [103.83, 1.295, 103.85, 1.315] as [number, number, number, number],
    center: [103.84, 1.305] as [number, number],
    zoom: 13,
  },
] as const;

export type PresetCity = (typeof PRESET_CITIES)[number];

export const AMENITY_OPTIONS = [
  { value: "hospital", label: "🏥 Hospitals", description: "Hospitals and clinics" },
  { value: "school", label: "🏫 Schools", description: "Schools, universities, colleges" },
  { value: "pharmacy", label: "💊 Pharmacies", description: "Pharmacies and chemists" },
  { value: "supermarket", label: "🛒 Supermarkets", description: "Supermarkets and grocery stores" },
  { value: "park", label: "🌳 Parks", description: "Parks, gardens, nature reserves" },
  { value: "library", label: "📚 Libraries", description: "Public libraries" },
] as const;

export function gradeColor(grade: string): string {
  switch (grade) {
    case "A": return "#22c55e";
    case "B": return "#84cc16";
    case "C": return "#eab308";
    case "D": return "#f97316";
    case "F": return "#ef4444";
    default:  return "#94a3b8";
  }
}

export function gradeDescription(grade: string, score: number): string {
  if (grade === "A") return `Excellent! ${score.toFixed(0)}% of homes are within walking distance.`;
  if (grade === "B") return `Good. ${score.toFixed(0)}% of homes are covered — some gaps remain.`;
  if (grade === "C") return `Fair. Only ${score.toFixed(0)}% of homes are within reach on foot.`;
  if (grade === "D") return `Poor. Just ${score.toFixed(0)}% of homes have walkable access.`;
  return `Critical. Only ${score.toFixed(0)}% of homes can reach this amenity on foot.`;
}
