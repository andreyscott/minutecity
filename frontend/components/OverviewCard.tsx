"use client";

import { OverviewResponse } from "@/lib/api";
import {
  AMENITY_META,
  gradeColor,
  overviewDescription,
  reachColor,
} from "@/lib/utils";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

interface OverviewCardProps {
  result: OverviewResponse;
}

const panelStyle = { background: "hsl(222 47% 9%)", border: "1px solid hsl(222 30% 18%)" };
const headingStyle = { color: "hsl(215 20% 55%)" };

function formatElapsed(ms?: number): string | null {
  if (ms == null) return null;
  if (ms >= 60_000) return `${(ms / 60_000).toFixed(1)} min`;
  if (ms >= 1_000) return `${(ms / 1_000).toFixed(1)} s`;
  return `${ms} ms`;
}

const HomesTooltip = ({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ value: number; payload: { label: string } }>;
}) => {
  if (!active || !payload?.length) return null;
  const { value, payload: row } = payload[0];
  return (
    <div
      style={{
        background: "hsl(222 47% 9%)",
        border: "1px solid hsl(222 30% 18%)",
        borderRadius: "8px",
        padding: "8px 12px",
        fontSize: "12px",
        color: "hsl(215 25% 92%)",
      }}
    >
      {value.toLocaleString()} homes reach {row.label}
    </div>
  );
};

export default function OverviewCard({ result }: OverviewCardProps) {
  const { score, grade, full_access_pct, per_amenity, distribution, elapsed_ms, cached } = result;
  const color = gradeColor(grade);
  const nTypes = result.amenity_types.length;
  const elapsedLabel = formatElapsed(elapsed_ms);

  const histogram = distribution.map((homes, reached) => ({
    reached: String(reached),
    label: `${reached} of ${nTypes}`,
    homes,
    fill: reachColor(reached, nTypes),
  }));

  // Weakest first: that is where a planner would look.
  const byCoverage = [...per_amenity].sort((a, b) => a.coverage_pct - b.coverage_pct);

  return (
    <div className="animate-fade-in space-y-4">
      {/* Score hero */}
      <div
        className="rounded-xl p-5 text-center"
        style={{
          background: "linear-gradient(135deg, hsl(222 47% 10%) 0%, hsl(222 47% 13%) 100%)",
          border: `1px solid ${color}33`,
        }}
      >
        <p className="text-xs font-medium uppercase tracking-widest mb-1" style={headingStyle}>
          15-Minute City Score
        </p>
        <div
          className="mx-auto my-3 w-24 h-24 rounded-full flex items-center justify-center font-bold text-5xl animate-pulse-glow"
          style={{ border: `3px solid ${color}`, color, background: `${color}18` }}
        >
          {grade}
        </div>
        <p className="text-4xl font-bold" style={{ color }}>
          {score.toFixed(1)}
          <span className="text-lg font-normal ml-1" style={headingStyle}>/ 100</span>
        </p>
        <p className="text-sm mt-2" style={{ color: "hsl(215 25% 70%)" }}>
          {overviewDescription(score, full_access_pct)}
        </p>
      </div>

      {/* Per-amenity coverage */}
      <div className="rounded-xl p-4" style={panelStyle}>
        <p className="text-xs font-semibold uppercase tracking-wider mb-3" style={headingStyle}>
          Homes within reach, by essential
        </p>
        <ul className="space-y-2.5">
          {byCoverage.map((item) => {
            const meta = AMENITY_META[item.amenity_type];
            const barColor = gradeColor(item.grade);
            return (
              <li key={item.amenity_type}>
                <div className="flex items-center justify-between text-sm mb-1">
                  <span style={{ color: "hsl(215 25% 85%)" }}>
                    {meta?.icon} {item.amenity_label}
                    <span className="text-xs ml-1.5" style={{ color: "hsl(215 20% 50%)" }}>
                      ({item.amenity_count} found)
                    </span>
                  </span>
                  <span className="font-semibold" style={{ color: barColor }}>
                    {item.coverage_pct.toFixed(0)}%
                  </span>
                </div>
                <div
                  className="h-1.5 rounded-full overflow-hidden"
                  style={{ background: "hsl(222 30% 18%)" }}
                  role="meter"
                  aria-label={`${item.amenity_label} coverage`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={item.coverage_pct}
                >
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${Math.min(100, item.coverage_pct)}%`, background: barColor }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      {/* Distribution of homes by number of essentials reached */}
      <div className="rounded-xl p-4" style={panelStyle}>
        <p className="text-xs font-semibold uppercase tracking-wider mb-3" style={headingStyle}>
          Essentials reachable per home
        </p>
        <ResponsiveContainer width="100%" height={130}>
          <BarChart data={histogram} margin={{ top: 0, right: 0, left: -20, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="hsl(222 30% 18%)" vertical={false} />
            <XAxis
              dataKey="reached"
              tick={{ fill: "hsl(215 20% 55%)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              tick={{ fill: "hsl(215 20% 55%)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              allowDecimals={false}
            />
            <Tooltip content={<HomesTooltip />} cursor={{ fill: "hsl(222 30% 14%)" }} />
            <Bar dataKey="homes" radius={[4, 4, 0, 0]}>
              {histogram.map((row) => (
                <Cell key={row.reached} fill={row.fill} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
        <p className="text-xs mt-1 text-center" style={{ color: "hsl(215 20% 45%)" }}>
          Number of essentials within a {result.walk_minutes}-minute walk
        </p>
      </div>

      {/* Details */}
      <div className="rounded-xl p-4 space-y-2" style={panelStyle}>
        <p className="text-xs font-semibold uppercase tracking-wider mb-3" style={headingStyle}>
          Analysis Details
        </p>
        {[
          ["Residential Buildings", result.total_residential_buildings.toLocaleString()],
          ["Reach every essential", `${full_access_pct.toFixed(1)}%`],
          ["Walk Time", `${result.walk_minutes} min`],
          ["Walking Speed", `${result.walking_speed_kmh} km/h`],
        ].map(([label, value]) => (
          <div key={label} className="flex items-center justify-between py-1">
            <span className="text-sm" style={{ color: "hsl(215 20% 65%)" }}>{label}</span>
            <span className="text-sm font-semibold" style={{ color: "hsl(215 25% 92%)" }}>{value}</span>
          </div>
        ))}

        {(elapsedLabel || cached != null) && (
          <div
            className="flex items-center justify-between pt-2 mt-1"
            style={{ borderTop: "1px solid hsl(222 30% 18%)" }}
          >
            <span className="text-xs" style={{ color: "hsl(215 20% 50%)" }}>Analysis time</span>
            <span className="flex items-center gap-1.5">
              {cached && (
                <span
                  className="text-xs font-semibold px-1.5 py-0.5 rounded-full"
                  style={{
                    background: "hsl(199 89% 48% / 0.12)",
                    color: "hsl(199 89% 48%)",
                    border: "1px solid hsl(199 89% 48% / 0.3)",
                  }}
                >
                  ⚡ Cached
                </span>
              )}
              {elapsedLabel && (
                <span className="text-xs font-semibold" style={{ color: "hsl(215 25% 75%)" }}>
                  {elapsedLabel}
                </span>
              )}
            </span>
          </div>
        )}
      </div>

      <p className="text-xs text-center" style={{ color: "hsl(215 20% 40%)" }}>
        Data ©{" "}
        <a
          href="https://www.openstreetmap.org/copyright"
          target="_blank"
          rel="noopener noreferrer"
          className="underline hover:opacity-80"
          style={{ color: "hsl(199 89% 48%)" }}
        >
          OpenStreetMap contributors
        </a>
      </p>
    </div>
  );
}
