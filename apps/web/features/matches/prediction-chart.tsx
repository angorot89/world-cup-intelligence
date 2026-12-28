"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatPercent } from "@/lib/format";
import type { ProductPrediction } from "@/lib/api/client";

const colors = [
  "var(--color-primary)",
  "var(--color-warning)",
  "var(--color-muted-foreground)",
];

export function PredictionChart({
  prediction,
  teamA,
  teamB,
}: {
  prediction: ProductPrediction;
  teamA: string;
  teamB: string;
}) {
  const data = [
    { outcome: teamA, probability: prediction.probabilities.winA },
    { outcome: "Draw", probability: prediction.probabilities.draw },
    { outcome: teamB, probability: prediction.probabilities.winB },
  ];
  return (
    <div>
      <div className="h-64 w-full" aria-label="Outcome probability chart">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            margin={{ top: 24, right: 14, left: 0, bottom: 8 }}
          >
            <CartesianGrid
              strokeDasharray="3 3"
              vertical={false}
              opacity={0.28}
            />
            <XAxis dataKey="outcome" tick={{ fontSize: 12 }} interval={0} />
            <YAxis
              domain={[0, 1]}
              tickFormatter={(value: number) => formatPercent(value)}
              width={44}
              tick={{ fontSize: 11 }}
            />
            <Tooltip formatter={(value) => formatPercent(Number(value), 1)} />
            <Bar dataKey="probability" radius={[6, 6, 0, 0]}>
              {data.map((item, index) => (
                <Cell key={item.outcome} fill={colors[index]!} />
              ))}
              <LabelList
                dataKey="probability"
                position="top"
                formatter={(value: unknown) => formatPercent(Number(value), 1)}
                className="fill-foreground text-xs font-semibold"
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="sr-only">
        {data.map((item) => (
          <p key={item.outcome}>
            {item.outcome}: {formatPercent(item.probability, 1)}
          </p>
        ))}
      </div>
    </div>
  );
}
