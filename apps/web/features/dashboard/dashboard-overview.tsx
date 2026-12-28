"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
} from "@world-cup/ui/components/card";
import { CalendarDays, Database, Sparkles } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import { footballApi } from "@/lib/api/client";

import { MatchCard } from "../matches/match-card";

export function DashboardOverview() {
  const query = useQuery({
    queryKey: ["dashboard-matches"],
    queryFn: () =>
      footballApi.matches({ page: 1, pageSize: 6, scope: "current" }),
  });

  if (query.isPending) return <LoadingCards count={3} />;
  if (query.isError) {
    return (
      <div className="space-y-4">
        <NoData
          title="No official tournament data has been ingested"
          description="Fixtures, predictions, and simulations remain empty until verified providers are connected. The application does not substitute demonstration teams, scores, or probabilities for real data."
        />
        <DataError error={query.error} retry={() => void query.refetch()} />
      </div>
    );
  }
  if (query.data.items.length === 0) {
    return (
      <NoData
        title="No official tournament data has been ingested"
        description="Fixtures, predictions, and simulations remain empty until verified providers are connected. The application does not substitute demonstration teams, scores, or probabilities for real data."
      />
    );
  }

  const live = query.data.items.filter(
    (match) => match.status === "live",
  ).length;
  const completed = query.data.items.filter(
    (match) => match.status === "completed",
  ).length;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-3">
        {[
          {
            label: "Verified fixtures",
            value: query.data.total,
            icon: CalendarDays,
          },
          { label: "Completed in view", value: completed, icon: Sparkles },
          { label: "Live in view", value: live, icon: Database },
        ].map(({ label, value, icon: Icon }) => (
          <Card key={label}>
            <CardHeader className="pb-2">
              <Icon aria-hidden="true" className="size-4 text-primary" />
              <CardDescription>{label}</CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-3xl font-bold tabular-nums">
                {value.toLocaleString()}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>
      <div className="flex items-end justify-between gap-4">
        <div>
          <Badge variant="secondary">Match center</Badge>
          <h2 className="mt-2 text-xl font-semibold">
            Latest verified fixtures
          </h2>
        </div>
        <Link
          className="text-sm font-semibold text-primary hover:underline"
          href={"/matches" as Route}
        >
          View all matches
        </Link>
      </div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {query.data.items.map((match) => (
          <MatchCard key={match.id} match={match} />
        ))}
      </div>
    </div>
  );
}
