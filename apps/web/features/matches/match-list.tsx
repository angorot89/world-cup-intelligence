"use client";

import { useQuery } from "@tanstack/react-query";
import { Button } from "@world-cup/ui/components/button";
import { Input } from "@world-cup/ui/components/input";
import {
  ChevronLeft,
  ChevronRight,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import { useState } from "react";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import { footballApi } from "@/lib/api/client";

import { MatchCard } from "./match-card";

const selectClass =
  "h-10 rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring";

export function MatchList({
  scope = "current",
}: {
  scope?: "current" | "historical";
}) {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [stage, setStage] = useState("");
  const [status, setStatus] = useState("");
  const pageSize = 24;
  const filters = {
    page,
    pageSize,
    search,
    stage,
    status,
    scope,
  } as const;
  const query = useQuery({
    queryKey: ["matches", filters],
    queryFn: () => footballApi.matches(filters),
  });

  function resetPage(action: () => void) {
    setPage(1);
    action();
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border bg-card p-4 shadow-sm">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <SlidersHorizontal aria-hidden="true" className="size-4" />
          Filter matches
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(14rem,2fr)_1fr_1fr]">
          <label className="relative">
            <span className="sr-only">Search teams, venue, or city</span>
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              value={search}
              onChange={(event) =>
                resetPage(() => setSearch(event.target.value))
              }
              placeholder="Search teams, venue, or city"
              className="pl-9"
            />
          </label>
          <label>
            <span className="sr-only">Stage</span>
            <Input
              value={stage}
              onChange={(event) =>
                resetPage(() => setStage(event.target.value))
              }
              placeholder="Stage"
            />
          </label>
          <label>
            <span className="sr-only">Match status</span>
            <select
              className={`${selectClass} w-full`}
              value={status}
              onChange={(event) =>
                resetPage(() => setStatus(event.target.value))
              }
            >
              <option value="">All statuses</option>
              <option value="scheduled">Scheduled</option>
              <option value="live">Live</option>
              <option value="completed">Completed</option>
              <option value="postponed">Postponed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </label>
        </div>
      </div>

      {query.isPending ? <LoadingCards count={6} /> : null}
      {query.isError ? (
        <DataError error={query.error} retry={() => void query.refetch()} />
      ) : null}
      {query.data?.items.length === 0 ? (
        <NoData
          title={
            scope === "historical"
              ? "No historical matches found"
              : "No matches found"
          }
          description={
            scope === "historical"
              ? "No source-backed historical match records match these filters. Ingest a licensed historical source or broaden the filters."
              : "No verified tournament fixtures match these filters. The application does not create placeholder teams or fixtures."
          }
        />
      ) : null}
      {query.data && query.data.items.length > 0 ? (
        <>
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {query.data.total.toLocaleString()} verified match
            {query.data.total === 1 ? "" : "es"}
          </p>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {query.data.items.map((match) => (
              <MatchCard key={match.id} match={match} />
            ))}
          </div>
          <div className="flex items-center justify-between border-t pt-5">
            <Button
              variant="outline"
              disabled={page <= 1 || query.isFetching}
              onClick={() => setPage((value) => Math.max(1, value - 1))}
            >
              <ChevronLeft aria-hidden="true" className="size-4" />
              Previous
            </Button>
            <span className="text-sm text-muted-foreground">
              Page {query.data.page} of{" "}
              {Math.max(1, Math.ceil(query.data.total / pageSize))}
            </span>
            <Button
              variant="outline"
              disabled={page * pageSize >= query.data.total || query.isFetching}
              onClick={() => setPage((value) => value + 1)}
            >
              Next
              <ChevronRight aria-hidden="true" className="size-4" />
            </Button>
          </div>
        </>
      ) : null}
    </div>
  );
}
