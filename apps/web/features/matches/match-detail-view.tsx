"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { CalendarClock, Gauge, LockKeyhole, MapPin } from "lucide-react";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import { footballApi } from "@/lib/api/client";
import { formatKickoff, formatPercent, humanize } from "@/lib/format";

import { PredictionChart } from "./prediction-chart";
import { ScorelineMatrix } from "./scoreline-matrix";
import { SimulationLauncher } from "./simulation-launcher";
import { SourceCoverage } from "./source-coverage";

function teamName(team: { name: string } | null, sourceSlot: string | null) {
  return team?.name ?? sourceSlot ?? "Team not confirmed";
}

function componentName(
  component: Record<string, unknown>,
  index: number,
): string {
  for (const key of ["name", "component", "model", "modelName"]) {
    if (typeof component[key] === "string") return component[key];
  }
  return `Component ${index + 1}`;
}

function componentSummary(component: Record<string, unknown>): string {
  const entries = Object.entries(component)
    .filter(([, value]) =>
      ["string", "number", "boolean"].includes(typeof value),
    )
    .slice(0, 6);
  return entries.length
    ? entries
        .map(([key, value]) => `${humanize(key)}: ${String(value)}`)
        .join(" · ")
    : "Structured component output retained; no scalar summary was supplied.";
}

export function MatchDetailView({ matchId }: { matchId: string }) {
  const query = useQuery({
    queryKey: ["match", matchId],
    queryFn: () => footballApi.match(matchId),
  });
  if (query.isPending) return <LoadingCards count={3} />;
  if (query.isError) {
    return (
      <DataError
        error={query.error}
        retry={() => void query.refetch()}
        title="Match unavailable"
      />
    );
  }
  const { match, prediction, sources } = query.data;
  const teamA = teamName(match.teamA, match.sourceSlotA);
  const teamB = teamName(match.teamB, match.sourceSlotB);
  const location = [match.venueName, match.venueCity]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="space-y-8">
      <section className="overflow-hidden rounded-2xl border bg-card shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
          <div className="flex flex-wrap gap-2">
            <Badge variant="secondary">{match.stageName}</Badge>
            {match.groupCode ? (
              <Badge variant="outline">Group {match.groupCode}</Badge>
            ) : null}
            <Badge
              variant={match.status === "live" ? "destructive" : "outline"}
            >
              {humanize(match.status)}
            </Badge>
          </div>
          <span className="text-xs text-muted-foreground">
            {match.tournament.name} · {match.tournament.edition}
          </span>
        </div>
        <div className="grid items-center gap-5 px-5 py-9 text-center sm:grid-cols-[1fr_auto_1fr]">
          <h1 className="text-2xl font-bold sm:text-3xl">{teamA}</h1>
          <div>
            {match.score ? (
              <>
                <p
                  className="text-4xl font-black tabular-nums"
                  aria-label={`Final score ${match.score.scoreAFinal} to ${match.score.scoreBFinal}`}
                >
                  {match.score.scoreAFinal}–{match.score.scoreBFinal}
                </p>
                <p className="mt-1 text-[0.65rem] font-semibold tracking-widest text-muted-foreground uppercase">
                  Final score
                </p>
              </>
            ) : (
              <p className="text-sm font-semibold text-muted-foreground">
                versus
              </p>
            )}
            {match.score?.scoreA90 !== null &&
            match.score?.scoreA90 !== undefined &&
            match.score.scoreB90 !== null ? (
              <p className="mt-1 text-xs text-muted-foreground">
                90 minutes {match.score.scoreA90}–{match.score.scoreB90}
              </p>
            ) : match.score ? (
              <p className="mt-1 text-xs text-muted-foreground">
                90-minute score unavailable from provider
              </p>
            ) : null}
            {match.score?.scoreAExtraTime !== null &&
            match.score?.scoreAExtraTime !== undefined &&
            match.score.scoreBExtraTime !== null ? (
              <p className="mt-1 text-xs text-muted-foreground">
                After extra time {match.score.scoreAExtraTime}–
                {match.score.scoreBExtraTime}
              </p>
            ) : null}
            {match.score?.scoreAPenalties !== null &&
            match.score?.scoreAPenalties !== undefined &&
            match.score.scoreBPenalties !== null ? (
              <p className="mt-1 text-xs text-muted-foreground">
                Penalties {match.score.scoreAPenalties}–
                {match.score.scoreBPenalties}
              </p>
            ) : null}
          </div>
          <h2 className="text-2xl font-bold sm:text-3xl">{teamB}</h2>
        </div>
        <div className="flex flex-wrap justify-center gap-x-6 gap-y-2 border-t px-5 py-4 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-2">
            <CalendarClock aria-hidden="true" className="size-4" />
            {formatKickoff(match.kickoffAt)}
          </span>
          {location ? (
            <span className="inline-flex items-center gap-2">
              <MapPin aria-hidden="true" className="size-4" />
              {location}
            </span>
          ) : null}
          <span>
            {match.neutralVenue ? "Neutral venue" : "Designated home venue"}
          </span>
        </div>
      </section>

      {prediction ? (
        <>
          <div className="grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle>Published outcome probabilities</CardTitle>
                  <Badge
                    variant={
                      prediction.confidence === "low" ? "warning" : "success"
                    }
                  >
                    {humanize(prediction.confidence)} confidence
                  </Badge>
                </div>
                <CardDescription>
                  Model estimate, not a fact or guarantee. Values sum to 100%
                  subject to rounding.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <PredictionChart
                  prediction={prediction}
                  teamA={teamA}
                  teamB={teamB}
                />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <Gauge aria-hidden="true" className="size-5 text-primary" />
                <CardTitle>Derived probabilities</CardTitle>
                <CardDescription>
                  Stored with the same immutable prediction.
                </CardDescription>
              </CardHeader>
              <CardContent className="grid grid-cols-2 gap-3">
                {[
                  [
                    "Expected goals",
                    `${prediction.expectedGoalsA.toFixed(2)} – ${prediction.expectedGoalsB.toFixed(2)}`,
                  ],
                  [
                    "Both teams score",
                    formatPercent(prediction.bothTeamsScore, 1),
                  ],
                  ["Over 2.5 goals", formatPercent(prediction.over25, 1)],
                  [
                    `${teamA} clean sheet`,
                    formatPercent(prediction.cleanSheetA, 1),
                  ],
                  [
                    `${teamB} clean sheet`,
                    formatPercent(prediction.cleanSheetB, 1),
                  ],
                  [
                    "Data completeness",
                    formatPercent(prediction.dataCompleteness, 0),
                  ],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-lg bg-muted p-3">
                    <p className="text-xs text-muted-foreground">{label}</p>
                    <p className="mt-1 font-bold tabular-nums">{value}</p>
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Scoreline probability matrix</CardTitle>
              <CardDescription>
                Every populated cell is stored in the published distribution.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ScorelineMatrix
                scorelines={prediction.scorelineDistribution}
                teamA={teamA}
                teamB={teamB}
              />
            </CardContent>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Model components</CardTitle>
                <CardDescription>
                  Persisted component output. Fields are shown only when
                  supplied by the model.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {prediction.componentOutputs.length ? (
                  <ul className="space-y-3">
                    {prediction.componentOutputs.map((component, index) => (
                      <li
                        key={`${componentName(component, index)}-${index}`}
                        className="rounded-lg border p-3"
                      >
                        <p className="font-semibold">
                          {componentName(component, index)}
                        </p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {componentSummary(component)}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No component outputs were stored.
                  </p>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <LockKeyhole
                  aria-hidden="true"
                  className="size-5 text-primary"
                />
                <CardTitle>Immutable publication record</CardTitle>
                <CardDescription>{prediction.explanation}</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
                  <dt className="text-muted-foreground">Model version</dt>
                  <dd className="overflow-hidden text-ellipsis text-right font-mono text-xs">
                    {prediction.modelVersionId}
                  </dd>
                  <dt className="text-muted-foreground">Cutoff</dt>
                  <dd className="text-right">
                    {formatKickoff(prediction.cutoffAt)}
                  </dd>
                  <dt className="text-muted-foreground">Published</dt>
                  <dd className="text-right">
                    {prediction.publishedAt
                      ? formatKickoff(prediction.publishedAt)
                      : "Not published"}
                  </dd>
                  <dt className="text-muted-foreground">Knowledge mode</dt>
                  <dd className="text-right">
                    {humanize(prediction.knowledgeMode)}
                  </dd>
                  <dt className="text-muted-foreground">Seed</dt>
                  <dd className="text-right font-mono">{prediction.seed}</dd>
                  <dt className="text-muted-foreground">Data snapshot</dt>
                  <dd className="overflow-hidden text-ellipsis text-right font-mono text-xs">
                    {prediction.dataSnapshotId}
                  </dd>
                  <dt className="text-muted-foreground">Configuration hash</dt>
                  <dd className="overflow-hidden text-ellipsis text-right font-mono text-xs">
                    {prediction.configurationSha256}
                  </dd>
                  <dt className="text-muted-foreground">Code revision</dt>
                  <dd className="overflow-hidden text-ellipsis text-right font-mono text-xs">
                    {prediction.codeRevision}
                  </dd>
                </dl>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Generate a watchable replay</CardTitle>
              <CardDescription>
                This authenticated analyst action queues a deterministic
                detailed-event job.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <SimulationLauncher matchId={match.id} />
            </CardContent>
          </Card>
        </>
      ) : (
        <NoData
          title="No immutable prediction available"
          description="A prediction appears only after feature, model, and leakage-validation prerequisites exist. No probability has been inferred in the browser."
        />
      )}

      <SourceCoverage sources={sources} gaps={prediction?.coverageGaps ?? []} />
    </div>
  );
}
