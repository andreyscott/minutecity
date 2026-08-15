"use client";

import { AnalyzeResponse } from "@/lib/api";
import { gradeColor, gradeDescription } from "@/lib/utils";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from "recharts";

interface ScoreCardProps {
  result: AnalyzeResponse;
}

const CustomTooltip = ({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ value: number; name: string }>;
}) => {
  if (active && payload && payload.length) {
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
        <p>{`${payload[0].value.toFixed(1)}%`}</p>
      </div>
    );
  }
  return null;
};

export default function ScoreCard({ result }: ScoreCardProps) {
  const { score, grade, summary, elapsed_ms, cached } = result;
  const color = gradeColor(grade);
  const description = gradeDescription(grade, score);

  const chartData = [
    {
      name: "Covered",
      value: summary.coverage_pct,
      fill: color,
    },
    {
      name: "Not Covered",
      value: 100 - summary.coverage_pct,
      fill: "hsl(222 30% 18%)",
    },
  ];

  const statsData = [
    {
      label: "Residential Buildings",
      value: summary.total_residential_buildings.toLocaleString(),
    },
    {
      label: "Within Walking Distance",
      value: summary.covered_buildings.toLocaleString(),
    },
    {
      label: `${summary.amenity_label} Found`,
      value: summary.amenity_count.toLocaleString(),
    },
    {
      label: "Walk Time",
      value: `${summary.walk_minutes} min`,
    },
    {
      label: "Walking Speed",
      value: `${summary.walking_speed_kmh} km/h`,
    },
  ];

  // Format elapsed time into a human-readable string
  const elapsedLabel = elapsed_ms != null
    ? elapsed_ms >= 60_000
      ? `${(elapsed_ms / 60_000).toFixed(1)} min`
      : elapsed_ms >= 1_000
        ? `${(elapsed_ms / 1_000).toFixed(1)} s`
        : `${elapsed_ms} ms`
    : null;

  return (
    <div className="animate-fade-in space-y-4">
      {/* Score hero */}
      <div
        className="rounded-xl p-5 text-center"
        style={{
          background: `linear-gradient(135deg, hsl(222 47% 10%) 0%, hsl(222 47% 13%) 100%)`,
          border: `1px solid ${color}33`,
        }}
      >
        <p className="text-xs font-medium uppercase tracking-widest mb-1"
          style={{ color: "hsl(215 20% 55%)" }}>
          Accessibility Score
        </p>
        {/* Grade circle */}
        <div
          className="mx-auto my-3 w-24 h-24 rounded-full flex items-center justify-center font-bold text-5xl animate-pulse-glow"
          style={{
            border: `3px solid ${color}`,
            color,
            background: `${color}18`,
          }}
        >
          {grade}
        </div>
        <p className="text-4xl font-bold" style={{ color }}>
          {score.toFixed(1)}
          <span className="text-lg font-normal ml-1"
            style={{ color: "hsl(215 20% 55%)" }}>/ 100</span>
        </p>
        <p className="text-sm mt-2" style={{ color: "hsl(215 25% 70%)" }}>
          {description}
        </p>
      </div>

      {/* Coverage bar chart */}
      <div
        className="rounded-xl p-4"
        style={{ background: "hsl(222 47% 9%)", border: "1px solid hsl(222 30% 18%)" }}
      >
        <p className="text-xs font-semibold uppercase tracking-wider mb-3"
          style={{ color: "hsl(215 20% 55%)" }}>
          Coverage Breakdown
        </p>
        <ResponsiveContainer width="100%" height={120}>
          <BarChart
            data={chartData}
            margin={{ top: 0, right: 0, left: -20, bottom: 0 }}
          >
            <CartesianGrid
              strokeDasharray="3 3"
              stroke="hsl(222 30% 18%)"
              vertical={false}
            />
            <XAxis
              dataKey="name"
              tick={{ fill: "hsl(215 20% 55%)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              tick={{ fill: "hsl(215 20% 55%)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              domain={[0, 100]}
              tickFormatter={(v) => `${v}%`}
            />
            <Tooltip content={<CustomTooltip />} />
            <Bar dataKey="value" radius={[4, 4, 0, 0]}>
              {chartData.map((entry) => (
                <Cell key={entry.name} fill={entry.fill} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      {/* Stats table */}
      <div
        className="rounded-xl p-4 space-y-2"
        style={{ background: "hsl(222 47% 9%)", border: "1px solid hsl(222 30% 18%)" }}
      >
        <p className="text-xs font-semibold uppercase tracking-wider mb-3"
          style={{ color: "hsl(215 20% 55%)" }}>
          Analysis Details
        </p>
        {statsData.map((stat) => (
          <div key={stat.label} className="flex items-center justify-between py-1">
            <span className="text-sm" style={{ color: "hsl(215 20% 65%)" }}>
              {stat.label}
            </span>
            <span className="text-sm font-semibold" style={{ color: "hsl(215 25% 92%)" }}>
              {stat.value}
            </span>
          </div>
        ))}

        {/* Performance row — elapsed time + cache badge */}
        {(elapsedLabel || cached != null) && (
          <div
            className="flex items-center justify-between pt-2 mt-1"
            style={{ borderTop: "1px solid hsl(222 30% 18%)" }}
          >
            <span className="text-xs" style={{ color: "hsl(215 20% 50%)" }}>
              Analysis time
            </span>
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
                <span
                  className="text-xs font-semibold"
                  style={{ color: "hsl(215 25% 75%)" }}
                >
                  {elapsedLabel}
                </span>
              )}
            </span>
          </div>
        )}
      </div>

      {/* OSM attribution */}
      <p className="text-xs text-center" style={{ color: "hsl(215 20% 40%)" }}>
        Data © <a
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
