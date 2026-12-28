"use client";

import { useQuery } from "@tanstack/react-query";
import type { PlaybackSpeed } from "@world-cup/simulation-contracts";
import { PLAYBACK_SPEEDS } from "@world-cup/simulation-contracts";
import { Badge } from "@world-cup/ui/components/badge";
import { Button } from "@world-cup/ui/components/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { Pause, Play, RotateCcw } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useMemo } from "react";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import { footballApi } from "@/lib/api/client";
import { formatClock, formatPercent, humanize } from "@/lib/format";
import { useSimulationPlayerStore } from "@/stores/simulation-player-store";

import { eventAt, timelineDuration } from "./timeline";

const ThreePitch = dynamic(
  () => import("./three-pitch").then((module) => module.ThreePitch),
  {
    ssr: false,
    loading: () => (
      <div className="aspect-[25/16] animate-pulse rounded-xl bg-muted" />
    ),
  },
);

function Toggle({
  checked,
  onChange,
  children,
}: {
  checked: boolean;
  onChange: () => void;
  children: string;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-xs">
      <input
        type="checkbox"
        checked={checked}
        onChange={onChange}
        className="size-4 accent-primary"
      />
      {children}
    </label>
  );
}

export function SimulationPlayer({ simulationId }: { simulationId: string }) {
  const query = useQuery({
    queryKey: ["simulation", simulationId],
    queryFn: () => footballApi.simulation(simulationId),
    refetchInterval: (state) =>
      state.state.data?.status === "queued" ||
      state.state.data?.status === "pending" ||
      state.state.data?.status === "running"
        ? 2_000
        : false,
  });
  const player = useSimulationPlayerStore();
  const events = useMemo(() => query.data?.events ?? [], [query.data?.events]);
  const duration = useMemo(() => timelineDuration(events), [events]);
  const activeEvent = useMemo(
    () => eventAt(events, player.currentSecond),
    [events, player.currentSecond],
  );

  useEffect(() => {
    if (!query.data || query.data.status !== "completed" || duration <= 0)
      return;
    player.loadTimeline(duration, query.data.seed);
    return () => player.reset();
    // Loading is keyed by immutable simulation identity and duration.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query.data?.id, duration]);

  useEffect(() => {
    if (player.status !== "playing") return;
    const timer = window.setInterval(() => {
      const state = useSimulationPlayerStore.getState();
      state.seek(state.currentSecond + state.speed / 10);
    }, 100);
    return () => window.clearInterval(timer);
  }, [player.status]);

  if (query.isPending) return <LoadingCards count={3} />;
  if (query.isError) {
    return (
      <DataError
        error={query.error}
        retry={() => void query.refetch()}
        title="Replay unavailable"
      />
    );
  }
  const simulation = query.data;
  if (
    simulation.status === "queued" ||
    simulation.status === "pending" ||
    simulation.status === "running"
  ) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <p className="font-semibold">
            Structured event simulation is {simulation.status}.
          </p>
          <p className="mt-2 text-sm text-muted-foreground">
            This page will refresh when the deterministic event timeline is
            ready.
          </p>
        </CardContent>
      </Card>
    );
  }
  if (simulation.status === "failed") {
    return (
      <NoData
        title="Simulation failed"
        description={
          simulation.errorDetail ??
          "The engine did not publish a valid structured event timeline. No browser-generated replacement is shown."
        }
      />
    );
  }
  if (simulation.events.length === 0) {
    return (
      <NoData
        title="No replay events"
        description="The completed simulation contains no structured events, so the visual player remains unavailable."
      />
    );
  }
  const teamA = simulation.teamA?.name ?? "Side A not identified";
  const teamB = simulation.teamB?.name ?? "Side B not identified";
  const score =
    activeEvent?.scoreAfter ??
    (simulation.scoreA !== null && simulation.scoreB !== null
      ? { teamA: simulation.scoreA, teamB: simulation.scoreB }
      : null);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 rounded-xl border bg-card p-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="success">Completed replay</Badge>
            <Badge variant="outline">{humanize(simulation.mode)}</Badge>
          </div>
          <h1 className="mt-3 text-2xl font-bold">
            {teamA}{" "}
            <span className="tabular-nums">
              {score ? `${score.teamA}–${score.teamB}` : "score unavailable"}
            </span>{" "}
            {teamB}
          </h1>
        </div>
        <dl className="grid grid-cols-[auto_auto] gap-x-3 gap-y-1 text-xs">
          <dt className="text-muted-foreground">Engine</dt>
          <dd className="text-right">{simulation.engineVersion}</dd>
          <dt className="text-muted-foreground">Seed</dt>
          <dd className="text-right font-mono">{simulation.seed}</dd>
          <dt className="text-muted-foreground">Events</dt>
          <dd className="text-right tabular-nums">
            {simulation.events.length}
          </dd>
        </dl>
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="space-y-4">
          <ThreePitch
            simulation={simulation}
            activeEvent={activeEvent}
            currentSecond={player.currentSecond}
            showNames={player.showNames}
            showTacticalZones={player.showTacticalZones}
            showTrails={player.showTrails}
          />
          {!activeEvent?.playerStates?.length ? (
            <p className="rounded-md bg-warning/10 px-3 py-2 text-xs text-warning-foreground">
              This event feed does not include player tracking states. The pitch
              shows only supplied ball and event coordinates; no player positions
              are invented.
            </p>
          ) : null}
          <Card>
            <CardContent className="space-y-4 pt-5">
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="icon"
                  aria-label={
                    player.status === "playing" ? "Pause replay" : "Play replay"
                  }
                  onClick={
                    player.status === "playing" ? player.pause : player.play
                  }
                >
                  {player.status === "playing" ? (
                    <Pause aria-hidden="true" className="size-4" />
                  ) : (
                    <Play aria-hidden="true" className="size-4" />
                  )}
                </Button>
                <Button variant="outline" onClick={player.restartSameSeed}>
                  <RotateCcw aria-hidden="true" className="size-4" />
                  Restart same seed
                </Button>
                <div
                  className="ml-auto flex items-center gap-1"
                  aria-label="Playback speed"
                >
                  {PLAYBACK_SPEEDS.map((speed) => (
                    <Button
                      key={speed}
                      size="sm"
                      variant={player.speed === speed ? "secondary" : "ghost"}
                      aria-pressed={player.speed === speed}
                      onClick={() => player.setSpeed(speed as PlaybackSpeed)}
                    >
                      {speed}×
                    </Button>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-[3.5rem_1fr_3.5rem] items-center gap-3 text-xs tabular-nums">
                <span>{formatClock(player.currentSecond)}</span>
                <label>
                  <span className="sr-only">Replay timeline</span>
                  <input
                    type="range"
                    min={0}
                    max={duration}
                    step={1}
                    value={Math.min(player.currentSecond, duration)}
                    onChange={(event) =>
                      player.seek(Number(event.target.value))
                    }
                    className="w-full accent-primary"
                  />
                </label>
                <span className="text-right">{formatClock(duration)}</span>
              </div>
              <div className="flex flex-wrap gap-x-5 gap-y-2 border-t pt-4">
                <Toggle
                  checked={player.showCommentary}
                  onChange={player.toggleCommentary}
                >
                  Commentary
                </Toggle>
                <Toggle
                  checked={player.showNames}
                  onChange={player.toggleNames}
                >
                  Player labels
                </Toggle>
                <Toggle
                  checked={player.showTacticalZones}
                  onChange={player.toggleTacticalZones}
                >
                  Tactical zones
                </Toggle>
                <Toggle
                  checked={player.showTrails}
                  onChange={player.toggleTrails}
                >
                  Event trails
                </Toggle>
              </div>
            </CardContent>
          </Card>
        </div>

        <Card className="max-h-[48rem] overflow-hidden">
          <CardHeader>
            <CardTitle>Event timeline</CardTitle>
            <CardDescription>
              Select an event to scrub. Commentary is derived from event tokens
              and outcomes.
            </CardDescription>
          </CardHeader>
          <CardContent className="max-h-[39rem] overflow-y-auto">
            {player.showCommentary ? (
              <ol className="space-y-2">
                {simulation.events.map((event) => {
                  const selected = event.eventId === activeEvent?.eventId;
                  return (
                    <li key={event.eventId}>
                      <button
                        type="button"
                        onClick={() => {
                          player.seek(event.matchSecond);
                          player.selectEvent(event.eventId);
                        }}
                        className={`w-full rounded-lg border p-3 text-left text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring ${
                          selected
                            ? "border-primary bg-primary/10"
                            : "hover:bg-muted"
                        }`}
                      >
                        <span className="flex items-center justify-between gap-2">
                          <span className="font-semibold">
                            {humanize(event.eventType)}
                          </span>
                          <span className="tabular-nums text-muted-foreground">
                            {formatClock(event.matchSecond)}
                          </span>
                        </span>
                        <span className="mt-1 block text-muted-foreground">
                          {event.outcome}
                        </span>
                        {event.expectedGoals !== undefined ? (
                          <span className="mt-1 block">
                            xG {event.expectedGoals.toFixed(3)}
                          </span>
                        ) : null}
                      </button>
                    </li>
                  );
                })}
              </ol>
            ) : (
              <p className="text-sm text-muted-foreground">
                Commentary is hidden.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      {simulation.aggregatePrediction ? (
        <Card>
          <CardHeader>
            <CardTitle>Aggregate prediction relationship</CardTitle>
            <CardDescription>
              A single replay is one coherent draw; it does not replace the
              many-run probability distribution.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-3">
            {[
              [
                `${teamA} win`,
                simulation.aggregatePrediction.probabilities.winA,
              ],
              ["Draw", simulation.aggregatePrediction.probabilities.draw],
              [
                `${teamB} win`,
                simulation.aggregatePrediction.probabilities.winB,
              ],
            ].map(([label, probability]) => (
              <div
                key={String(label)}
                className="rounded-lg bg-muted p-3 text-center"
              >
                <p className="text-xs text-muted-foreground">{String(label)}</p>
                <p className="mt-1 text-xl font-bold">
                  {formatPercent(Number(probability), 1)}
                </p>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      {simulation.statistics.length ? (
        <Card>
          <CardHeader>
            <CardTitle>Replay statistics</CardTitle>
            <CardDescription>
              Statistics accumulated from the same structured event ledger.
            </CardDescription>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full min-w-[42rem] text-sm">
              <thead className="border-b text-xs text-muted-foreground">
                <tr>
                  <th className="pb-2 text-left">Team</th>
                  <th className="pb-2 text-right">Goals</th>
                  <th className="pb-2 text-right">Shots</th>
                  <th className="pb-2 text-right">On target</th>
                  <th className="pb-2 text-right">xG</th>
                  <th className="pb-2 text-right">Passes</th>
                  <th className="pb-2 text-right">Fouls</th>
                  <th className="pb-2 text-right">Cards</th>
                </tr>
              </thead>
              <tbody>
                {simulation.statistics.map((statistic) => (
                  <tr key={statistic.teamId} className="border-b last:border-0">
                    <th className="py-3 text-left font-semibold">
                      {statistic.teamId === simulation.teamA?.id
                        ? teamA
                        : statistic.teamId === simulation.teamB?.id
                          ? teamB
                          : statistic.teamId}
                    </th>
                    <td className="py-3 text-right">
                      {statistic.goals ?? "—"}
                    </td>
                    <td className="py-3 text-right">
                      {statistic.shots ?? "—"}
                    </td>
                    <td className="py-3 text-right">
                      {statistic.shotsOnTarget ?? "—"}
                    </td>
                    <td className="py-3 text-right">
                      {statistic.expectedGoals?.toFixed(2) ?? "—"}
                    </td>
                    <td className="py-3 text-right">
                      {statistic.passesCompleted ?? "—"}/
                      {statistic.passesAttempted ?? "—"}
                    </td>
                    <td className="py-3 text-right">
                      {statistic.fouls ?? "—"}
                    </td>
                    <td className="py-3 text-right">
                      {statistic.yellowCards ?? "—"}/{statistic.redCards ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
