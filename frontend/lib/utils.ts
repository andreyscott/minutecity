import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Preset Nigerian cities — all covered by nigeria-260809.osm.pbf */
export const PRESET_CITIES = [
  {
    name: "Lagos Island",
    bbox: [3.355, 6.43, 3.455, 6.51] as [number, number, number, number],
    center: [3.405, 6.47] as [number, number],
    zoom: 13,
  },
  {
    name: "Lagos Mainland",
    bbox: [3.34, 6.51, 3.44, 6.59] as [number, number, number, number],
    center: [3.39, 6.55] as [number, number],
    zoom: 13,
  },
  {
    name: "Abuja (CBD)",
    bbox: [7.46, 9.04, 7.55, 9.10] as [number, number, number, number],
    center: [7.505, 9.07] as [number, number],
    zoom: 13,
  },
  {
    name: "Kano City",
    bbox: [8.49, 11.99, 8.57, 12.06] as [number, number, number, number],
    center: [8.53, 12.025] as [number, number],
    zoom: 13,
  },
  {
    name: "Port Harcourt",
    bbox: [6.99, 4.77, 7.08, 4.85] as [number, number, number, number],
    center: [7.035, 4.81] as [number, number],
    zoom: 13,
  },
  {
    name: "Ibadan (Centre)",
    bbox: [3.87, 7.36, 3.96, 7.43] as [number, number, number, number],
    center: [3.915, 7.395] as [number, number],
    zoom: 13,
  },
  {
    name: "Enugu",
    bbox: [7.47, 6.41, 7.54, 6.47] as [number, number, number, number],
    center: [7.505, 6.44] as [number, number],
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
