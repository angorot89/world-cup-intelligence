"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Badge } from "@world-cup/ui/components/badge";
import { Button } from "@world-cup/ui/components/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { Input } from "@world-cup/ui/components/input";
import { Dices, LockKeyhole, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import type {
  JobAccepted,
  TournamentBracket,
  TournamentProbabilities,
} from "@/lib/api/client";
import { footballApi } from "@/lib/api/client";
import { formatKickoff, formatPercent, humanize } from "@/lib/format";

import { TournamentChart } from "./tournament-chart";

const rounds = [
  ["R32", "roundOf32"],
  ["R16", "roundOf16"],
  ["QF", "quarterfinal"],
  ["SF", "semifinal"],
  ["Final", "final"],
  ["Champion", "champion"],
] as const;

function OfficialBracket({ bracket }: { bracket: TournamentBracket }) {
  const bracketRounds = Object.entries(bracket.rounds);
  if (bracketRounds.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No bracket rounds are available.
      </p>
    );
  }
  return (
    <div className="grid min-w-[50rem] auto-cols-[15rem] grid-flow-col gap-4">
      {bracketRounds.map(([round, matches]) => (
        <section key={round} aria-labelledby={`bracket-${round}`}>
          <h3 id={`bracket-${round}`} className="mb-3 text-sm font-semibold">
            {round}
          </h3>
          <ol className="space-y-3">
            {matches.map((fixture) => (
              <li
                key={fixture.match.id}
                className="rounded-lg border bg-background p-3 text-xs"
              >
                <div className="space-y-2">
                  {fixture.slots.map((slot) => (
                    <div
                      key={slot.side}
                      className="flex items-center justify-between gap-2"
                    >
                      <span
                        className={
                          slot.resolvedTeam
                            ? "font-semibold"
                            : "text-muted-foreground"
                        }
                      >
                        {slot.resolvedTeam?.name ?? slot.sourceSlot}
                      </span>
                      <span>{slot.side}</span>
                    </div>
                  ))}
                </div>
                <div className="mt-3 flex items-center justify-between border-t pt-2 text-muted-foreground">
                  <time dateTime={fixture.match.kickoffAt}>
                    {formatKickoff(fixture.match.kickoffAt)}
                  </time>
                  {fixture.match.score ? (
                    <span className="font-semibold text-foreground tabular-nums">
                      {fixture.match.score.scoreAFinal}–
                      {fixture.match.score.scoreBFinal}
                      <span className="ml-1 text-[0.6rem] tracking-wide text-muted-foreground uppercase">
                        Final
                      </span>
                    </span>
                  ) : null}
                </div>
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
}

function ProbabilityTable({
  simulation,
}: {
  simulation: TournamentProbabilities;
}) {
  const [search, setSearch] = useState("");
  const rows = useMemo(
    () =>
      [...simulation.teams]
        .filter((item) =>
          item.team.name.toLowerCase().includes(search.toLowerCase()),
        )
        .sort((a, b) => b.champion - a.champion),
    [search, simulation.teams],
  );
  return (
    <div className="space-y-4">
      <label className="relative block max-w-sm">
        <span className="sr-only">Filter teams</span>
        <Search
          aria-hidden="true"
          className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
        />
        <Input
          className="pl-9"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Filter teams"
        />
      </label>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[46rem] text-left text-sm">
          <thead className="border-b text-xs text-muted-foreground">
            <tr>
              <th className="pb-3">Team</th>
              {rounds.map(([label]) => (
                <th key={label} className="pb-3 text-right">
                  {label}
                </th>
              ))}
              <th className="pb-3 text-right">Third</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item) => (
              <tr key={item.team.id} className="border-b last:border-0">
                <th className="py-3 font-semibold">
                  {item.team.name}
                  {item.team.fifaCode ? (
                    <span className="ml-2 text-xs font-normal text-muted-foreground">
                      {item.team.fifaCode}
                    </span>
                  ) : null}
                </th>
                {rounds.map(([, key]) => (
                  <td key={key} className="py-3 text-right tabular-nums">
                    {formatPercent(item[key], 1)}
                  </td>
                ))}
                <td className="py-3 text-right tabular-nums">
                  {formatPercent(item.thirdPlace, 1)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function AdvancementLadder({
  simulation,
}: {
  simulation: TournamentProbabilities;
}) {
  return (
    <div className="grid min-w-[54rem] grid-cols-6 gap-3">
      {rounds.map(([label, key]) => (
        <section key={key} aria-labelledby={`round-${key}`}>
          <h3
            id={`round-${key}`}
            className="mb-2 text-xs font-semibold text-muted-foreground"
          >
            {label}
          </h3>
          <ol className="space-y-2">
            {[...simulation.teams]
              .sort((a, b) => b[key] - a[key])
              .slice(
                0,
                key === "roundOf32"
                  ? 32
                  : key === "roundOf16"
                    ? 16
                    : key === "quarterfinal"
                      ? 8
                      : key === "semifinal"
                        ? 4
                        : key === "final"
                          ? 2
                          : 1,
              )
              .map((team) => (
                <li
                  key={team.team.id}
                  className="rounded-md border bg-background p-2 text-xs"
                >
                  <span className="block truncate font-medium">
                    {team.team.fifaCode ?? team.team.name}
                  </span>
                  <span className="text-muted-foreground">
                    {formatPercent(team[key], 1)}
                  </span>
                </li>
              ))}
          </ol>
        </section>
      ))}
    </div>
  );
}

export function TournamentLab() {
  const [iterations, setIterations] = useState(100_000);
  const [seed, setSeed] = useState(2026);
  const [acceptedJob, setAcceptedJob] = useState<JobAccepted | null>(null);
  const tournament = useQuery({
    queryKey: ["current-tournament"],
    queryFn: footballApi.currentTournament,
  });
  const probabilities = useQuery({
    queryKey: ["tournament-probabilities", tournament.data?.id],
    queryFn: () => footballApi.tournamentProbabilities(tournament.data!.id),
    enabled: Boolean(tournament.data?.id),
  });
  const bracket = useQuery({
    queryKey: ["tournament-bracket", tournament.data?.id],
    queryFn: () => footballApi.tournamentBracket(tournament.data!.id),
    enabled: Boolean(tournament.data?.id),
  });
  const simulate = useMutation({
    mutationFn: () =>
      footballApi.simulateTournament(tournament.data!.id, iterations, seed),
    onSuccess: setAcceptedJob,
  });
  const job = useQuery({
    queryKey: ["simulation-job", acceptedJob?.jobId],
    queryFn: () => footballApi.simulation(acceptedJob!.jobId),
    enabled: Boolean(acceptedJob?.jobId),
    refetchInterval: (query) =>
      ["completed", "failed"].includes(query.state.data?.status ?? "")
        ? false
        : 2_000,
  });

  useEffect(() => {
    if (job.data?.status === "completed") void probabilities.refetch();
    // Refetch only when the queued job crosses its terminal boundary.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data?.status]);

  if (tournament.isPending) return <LoadingCards count={3} />;
  if (tournament.isError) {
    return (
      <DataError
        error={tournament.error}
        retry={() => void tournament.refetch()}
        title="Tournament state unavailable"
      />
    );
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>{tournament.data.name}</CardTitle>
              <CardDescription className="mt-1">
                {tournament.data.edition} · {tournament.data.status}
              </CardDescription>
            </div>
            <Badge variant="success">
              <LockKeyhole aria-hidden="true" className="mr-1 size-3" />
              Completed-result lock policy
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-3 md:grid-cols-[1fr_1fr_auto]">
            <label className="text-sm">
              <span className="mb-1 block font-medium">Iterations</span>
              <Input
                type="number"
                min={1_000}
                max={1_000_000}
                step={1_000}
                value={iterations}
                onChange={(event) => setIterations(Number(event.target.value))}
              />
            </label>
            <label className="text-sm">
              <span className="mb-1 block font-medium">Seed</span>
              <Input
                type="number"
                min={0}
                max={2_147_483_647}
                value={seed}
                onChange={(event) => setSeed(Number(event.target.value))}
              />
            </label>
            <Button
              className="self-end"
              disabled={
                simulate.isPending ||
                !Number.isInteger(iterations) ||
                iterations < 1_000 ||
                iterations > 1_000_000 ||
                !Number.isInteger(seed) ||
                seed < 0
              }
              onClick={() => simulate.mutate()}
            >
              <Dices aria-hidden="true" className="size-4" />
              {simulate.isPending ? "Simulating…" : "Run simulation"}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Official completed results remain fixed; only unplayed fixtures are
            sampled.
          </p>
          {simulate.isError ? <DataError error={simulate.error} /> : null}
          {acceptedJob ? (
            <p className="rounded-md bg-muted p-3 text-sm" aria-live="polite">
              Job {acceptedJob.jobId} is{" "}
              {humanize(job.data?.status ?? acceptedJob.status)}.
              {job.data?.errorDetail ? ` ${job.data.errorDetail}` : ""}
            </p>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Official bracket mapping</CardTitle>
          <CardDescription>
            Slots and resolved teams come from persisted tournament state, never
            from a UI template.
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          {bracket.isPending ? <LoadingCards count={3} /> : null}
          {bracket.isError ? (
            <DataError
              error={bracket.error}
              retry={() => void bracket.refetch()}
            />
          ) : null}
          {bracket.data ? <OfficialBracket bracket={bracket.data} /> : null}
        </CardContent>
      </Card>

      {probabilities.isPending ? <LoadingCards count={3} /> : null}
      {probabilities.isError ? (
        <DataError
          error={probabilities.error}
          retry={() => void probabilities.refetch()}
        />
      ) : null}
      {probabilities.data && probabilities.data.teams.length === 0 ? (
        <NoData
          title="No tournament probabilities published"
          description="A probability table appears only after the verified 48-team state and bracket mapping have passed validation and a seeded simulation has completed."
        />
      ) : null}
      {probabilities.data?.teams.length ? (
        <>
          <div className="grid gap-4 lg:grid-cols-[0.8fr_1.2fr]">
            <Card>
              <CardHeader>
                <CardTitle>Championship probability</CardTitle>
                <CardDescription>
                  Highest current probabilities from this run.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <TournamentChart probabilities={probabilities.data.teams} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Run provenance</CardTitle>
                <CardDescription>
                  Inputs needed to reproduce this Monte Carlo summary.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-3 text-sm">
                  <dt className="text-muted-foreground">Iterations</dt>
                  <dd className="text-right font-semibold tabular-nums">
                    {probabilities.data.iterations.toLocaleString()}
                  </dd>
                  <dt className="text-muted-foreground">Seed</dt>
                  <dd className="text-right font-mono">
                    {probabilities.data.seed}
                  </dd>
                  <dt className="text-muted-foreground">Simulation</dt>
                  <dd className="overflow-hidden text-ellipsis text-right font-mono text-xs">
                    {probabilities.data.simulationId}
                  </dd>
                  <dt className="text-muted-foreground">Created</dt>
                  <dd className="text-right">
                    {formatKickoff(probabilities.data.createdAt)}
                  </dd>
                  <dt className="text-muted-foreground">State hash</dt>
                  <dd className="overflow-hidden text-ellipsis text-right font-mono text-xs">
                    {probabilities.data.stateSnapshotSha256}
                  </dd>
                </dl>
              </CardContent>
            </Card>
          </div>
          <Card>
            <CardHeader>
              <CardTitle>Projected advancement ladder</CardTitle>
              <CardDescription>
                The most likely occupants at each stage; this is a probability
                ranking, not a fabricated head-to-head bracket.
              </CardDescription>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <AdvancementLadder simulation={probabilities.data} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>All team probabilities</CardTitle>
              <CardDescription>
                Sort order is championship probability.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ProbabilityTable simulation={probabilities.data} />
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
