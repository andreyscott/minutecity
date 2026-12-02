import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Preset cities available for analysis */
export const PRESET_CITIES = [
  {
    name: "Lagos",
    bbox: [3.355, 6.43, 3.455, 6.51] as [number, number, number, number],
    center: [3.405, 6.47] as [number, number],
    zoom: 13,
  },
  {
    name: "Benin City",
    bbox: [5.6, 6.3, 5.7, 6.4] as [number, number, number, number],
    center: [5.65, 6.35] as [number, number],
    zoom: 13,
  },
  {
    name: "Abuja",
    bbox: [7.46, 9.04, 7.55, 9.10] as [number, number, number, number],
    center: [7.505, 9.07] as [number, number],
    zoom: 13,
  },
  {
    name: "London",
    bbox: [-0.15, 51.48, -0.05, 51.53] as [number, number, number, number],
    center: [-0.1, 51.505] as [number, number],
    zoom: 13,
  },
] as const;

export type PresetCity = (typeof PRESET_CITIES)[number];

export const AMENITY_OPTIONS = [
  { value: "all", label: "⭐ All essentials", description: "15-minute city score across every amenity type" },
  { value: "hospital", label: "🏥 Hospitals", description: "Hospitals and clinics" },
  { value: "school", label: "🏫 Schools", description: "Schools, universities, colleges" },
  { value: "pharmacy", label: "💊 Pharmacies", description: "Pharmacies and chemists" },
  { value: "supermarket", label: "🛒 Supermarkets", description: "Supermarkets and grocery stores" },
  { value: "park", label: "🌳 Parks", description: "Parks, gardens, nature reserves" },
  { value: "library", label: "📚 Libraries", description: "Public libraries" },
] as const;

/** Short name and map colour for each amenity type (used by the overview). */
export const AMENITY_META: Record<string, { short: string; icon: string; color: string }> = {
  hospital:    { short: "Hospital",    icon: "🏥", color: "#f472b6" },
  school:      { short: "School",      icon: "🏫", color: "#facc15" },
  pharmacy:    { short: "Pharmacy",    icon: "💊", color: "#34d399" },
  supermarket: { short: "Supermarket", icon: "🛒", color: "#fb923c" },
  park:        { short: "Park",        icon: "🌳", color: "#4ade80" },
  library:     { short: "Library",     icon: "📚", color: "#a78bfa" },
};

/**
 * Colour ramp for "how many essentials can this home reach":
 * index = number reached (0 … 6), red → green.
 */
export const REACH_COLORS = [
  "#ef4444", "#f97316", "#f59e0b", "#eab308", "#a3e635", "#4ade80", "#22c55e",
];

export function reachColor(reached: number, total: number): string {
  if (total <= 0) return REACH_COLORS[0];
  const idx = Math.round((reached / total) * (REACH_COLORS.length - 1));
  return REACH_COLORS[Math.max(0, Math.min(REACH_COLORS.length - 1, idx))];
}

/** Amenity types whose bit is *not* set in a building's reached_mask. */
export function missingTypes(mask: number, types: string[]): string[] {
  return types.filter((_, bit) => (mask & (1 << bit)) === 0);
}

export function overviewDescription(score: number, fullAccessPct: number): string {
  const full = `${fullAccessPct.toFixed(0)}% of homes reach every essential on foot.`;
  if (score >= 90) return `Excellent — a true 15-minute city. ${full}`;
  if (score >= 70) return `Good coverage, with some gaps. ${full}`;
  if (score >= 50) return `Mixed — most homes miss several essentials. ${full}`;
  return `Car-dependent — most essentials are out of walking reach. ${full}`;
}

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
