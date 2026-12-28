"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatPercent } from "@/lib/format";
import type { AdvancementProbability } from "@/lib/api/client";

export function TournamentChart({
  probabilities,
}: {
  probabilities: AdvancementProbability[];
}) {
  const data = [...probabilities]
    .sort((a, b) => b.champion - a.champion)
    .slice(0, 12)
    .map((item) => ({
      team: item.team.fifaCode ?? item.team.name,
      champion: item.champion,
    }));
  return (
    <div className="h-80" aria-label="Top championship probabilities chart">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={data}
          layout="vertical"
          margin={{ left: 10, right: 38 }}
        >
          <CartesianGrid
            strokeDasharray="3 3"
            horizontal={false}
            opacity={0.25}
          />
          <XAxis
            type="number"
            domain={[0, "dataMax"]}
            tickFormatter={(value: number) => formatPercent(value)}
            tick={{ fontSize: 11 }}
          />
          <YAxis
            type="category"
            dataKey="team"
            width={52}
            tick={{ fontSize: 11 }}
          />
          <Tooltip formatter={(value) => formatPercent(Number(value), 2)} />
          <Bar
            dataKey="champion"
            name="Champion"
            fill="var(--color-primary)"
            radius={[0, 5, 5, 0]}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
