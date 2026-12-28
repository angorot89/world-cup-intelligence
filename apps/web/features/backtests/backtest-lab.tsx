"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
import { Label } from "@world-cup/ui/components/label";
import {
  Beaker,
  CalendarClock,
  Eye,
  EyeOff,
  LockKeyhole,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import type {
  ProductBacktest,
  ProductBacktestCandidate,
  ProductEvaluation,
} from "@/lib/api/client";
import { ApiClientError, footballApi } from "@/lib/api/client";
import { formatKickoff, formatPercent, humanize } from "@/lib/format";

function metricNumber(
  evaluation: ProductEvaluation,
  key: string,
): number | null {
  const value = evaluation.metrics[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function candidateTeam(candidate: ProductBacktestCandidate, side: "A" | "B") {
  const team = side === "A" ? candidate.teamA : candidate.teamB;
  return team?.name ?? `Side ${side} identity unavailable`;
}

function localDateTimeValue(value: string): string {
  const date = new Date(value);
  const localTime = new Date(
    date.getTime() - date.getTimezoneOffset() * 60_000,
  );
  return localTime.toISOString().slice(0, 16);
}

function creationErrorTitle(error: unknown): string {
  if (
    error instanceof ApiClientError &&
    [
      "prerequisites_missing",
      "invalid_backtest_cutoff",
      "knowledge_mode_mismatch",
      "prediction_cutoff_mismatch",
    ].includes(error.code)
  ) {
    return "Backtest prerequisites not satisfied";
  }
  return "Unable to lock the blind backtest";
}

function BacktestCreator() {
  const queryClient = useQueryClient();
  const candidates = useQuery({
    queryKey: ["backtests", "candidates"],
    queryFn: () => footballApi.backtestCandidates(),
  });
  const [matchId, setMatchId] = useState("");
  const [cutoffAt, setCutoffAt] = useState("");
  const [seed, setSeed] = useState("2026");
  const [createdId, setCreatedId] = useState<string | null>(null);
  const effectiveMatchId = matchId || candidates.data?.items[0]?.id || "";
  const selectedCandidate =
    candidates.data?.items.find((item) => item.id === effectiveMatchId) ?? null;
  const seedNumber = Number(seed);
  const seedIsValid =
    seed.trim().length > 0 &&
    Number.isInteger(seedNumber) &&
    seedNumber >= 0 &&
    seedNumber <= 2_147_483_647;
  const cutoffDate = cutoffAt ? new Date(cutoffAt) : null;
  const cutoffIsValid =
    cutoffDate === null ||
    (!Number.isNaN(cutoffDate.getTime()) &&
      selectedCandidate !== null &&
      cutoffDate.getTime() <= new Date(selectedCandidate.kickoffAt).getTime());

  const create = useMutation({
    mutationFn: () =>
      footballApi.createBacktest({
        matchId: effectiveMatchId,
        ...(cutoffDate ? { cutoffAt: cutoffDate.toISOString() } : {}),
        knowledgeMode: "reconstructed",
        seed: seedNumber,
      }),
    onSuccess: async (backtest) => {
      setCreatedId(backtest.id);
      await queryClient.invalidateQueries({
        queryKey: ["backtests", "runs"],
      });
    },
  });

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <Beaker aria-hidden="true" className="mb-2 size-5 text-primary" />
            <CardTitle>Create a result-free historical run</CardTitle>
            <CardDescription className="mt-1 max-w-3xl">
              Choose from the dedicated candidate feed. The server rebuilds a
              cutoff-safe snapshot and locks a new prediction without sending an
              observed score to this screen.
            </CardDescription>
          </div>
          <Badge variant="outline">Reconstructed knowledge</Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-5">
        {candidates.isPending ? <LoadingCards count={1} /> : null}
        {candidates.isError ? (
          <DataError
            error={candidates.error}
            retry={() => void candidates.refetch()}
            title="Historical candidates unavailable"
          />
        ) : null}
        {candidates.data?.items.length === 0 ? (
          <NoData
            title="No result-free candidates available"
            description="Historical matches appear here after their kickoff has passed. No observed result is included in this candidate contract."
          />
        ) : null}
        {candidates.data?.items.length ? (
          <>
            <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(13rem,0.45fr)_minmax(9rem,0.25fr)]">
              <div className="space-y-2">
                <Label htmlFor="backtest-match">Historical match</Label>
                <select
                  id="backtest-match"
                  className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                  value={effectiveMatchId}
                  onChange={(event) => {
                    setMatchId(event.target.value);
                    setCutoffAt("");
                    setCreatedId(null);
                    create.reset();
                  }}
                >
                  {candidates.data.items.map((candidate) => (
                    <option key={candidate.id} value={candidate.id}>
                      {candidateTeam(candidate, "A")} vs{" "}
                      {candidateTeam(candidate, "B")} ·{" "}
                      {formatKickoff(candidate.kickoffAt)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="backtest-cutoff">Cutoff (optional)</Label>
                <Input
                  id="backtest-cutoff"
                  type="datetime-local"
                  max={
                    selectedCandidate
                      ? localDateTimeValue(selectedCandidate.kickoffAt)
                      : undefined
                  }
                  value={cutoffAt}
                  aria-invalid={!cutoffIsValid}
                  onChange={(event) => {
                    setCutoffAt(event.target.value);
                    setCreatedId(null);
                    create.reset();
                  }}
                />
                <p className="text-xs text-muted-foreground">
                  Blank defaults to kickoff.
                </p>
              </div>
              <div className="space-y-2">
                <Label htmlFor="backtest-seed">Seed</Label>
                <Input
                  id="backtest-seed"
                  type="number"
                  min={0}
                  max={2_147_483_647}
                  step={1}
                  value={seed}
                  aria-invalid={!seedIsValid}
                  onChange={(event) => {
                    setSeed(event.target.value);
                    setCreatedId(null);
                    create.reset();
                  }}
                />
              </div>
            </div>

            {selectedCandidate ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-muted/35 p-4 text-sm">
                <div>
                  <p className="font-semibold">
                    {candidateTeam(selectedCandidate, "A")} vs{" "}
                    {candidateTeam(selectedCandidate, "B")}
                  </p>
                  <p className="mt-1 inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                    <CalendarClock aria-hidden="true" className="size-3.5" />
                    Kickoff {formatKickoff(selectedCandidate.kickoffAt)}
                    {selectedCandidate.roundLabel
                      ? ` · ${selectedCandidate.roundLabel}`
                      : ""}
                  </p>
                </div>
                <Badge variant="secondary">
                  {selectedCandidate.predictionAvailable
                    ? "Prior prediction on record"
                    : "New prediction required"}
                </Badge>
              </div>
            ) : null}

            {!cutoffIsValid ? (
              <p className="text-sm text-destructive" role="alert">
                The information cutoff must not be later than kickoff.
              </p>
            ) : null}
            {!seedIsValid ? (
              <p className="text-sm text-destructive" role="alert">
                Seed must be a whole number from 0 to 2,147,483,647.
              </p>
            ) : null}
            {create.isError ? (
              <DataError
                error={create.error}
                title={creationErrorTitle(create.error)}
              />
            ) : null}
            {createdId ? (
              <div
                role="status"
                className="rounded-lg border border-success/30 bg-success/5 p-3 text-sm"
              >
                Blind run locked successfully. The immutable run is now listed
                below.
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
              <p className="max-w-2xl text-xs leading-relaxed text-muted-foreground">
                Knowledge mode is fixed to reconstructed. Creation can fail if
                the historical source window, baseline model, or passing leakage
                validation is unavailable; the API reports the exact missing
                prerequisite.
              </p>
              <Button
                disabled={
                  create.isPending ||
                  !effectiveMatchId ||
                  !seedIsValid ||
                  !cutoffIsValid
                }
                onClick={() => {
                  setCreatedId(null);
                  create.mutate();
                }}
              >
                <LockKeyhole aria-hidden="true" className="size-4" />
                {create.isPending
                  ? "Reconstructing and locking…"
                  : "Lock blind backtest"}
              </Button>
            </div>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

function BlindBacktestCard({ backtest }: { backtest: ProductBacktest }) {
  const [evaluation, setEvaluation] = useState<ProductEvaluation | null>(null);
  const reveal = useMutation({
    mutationFn: () => footballApi.revealBacktest(backtest.id),
    onSuccess: setEvaluation,
  });
  const teamA = backtest.match?.teamA?.name ?? "Side A identity unavailable";
  const teamB = backtest.match?.teamB?.name ?? "Side B identity unavailable";
  const prediction = backtest.prediction;
  const scoreA = evaluation ? metricNumber(evaluation, "scoreA90") : null;
  const scoreB = evaluation ? metricNumber(evaluation, "scoreB90") : null;

  return (
    <Card className="overflow-hidden">
      <CardHeader className="border-b bg-muted/35">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle className="text-base">
              {teamA} vs {teamB}
            </CardTitle>
            <CardDescription className="mt-1">
              {backtest.match
                ? formatKickoff(backtest.match.kickoffAt)
                : `Match ${backtest.matchId}`}
              {backtest.match?.roundLabel
                ? ` · ${backtest.match.roundLabel}`
                : ""}
            </CardDescription>
          </div>
          <Badge variant="success">
            <ShieldCheck aria-hidden="true" className="mr-1 size-3" />
            Validation attached
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-5 pt-5">
        <div>
          <p className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            Prediction locked before kickoff
          </p>
          <div className="grid grid-cols-3 gap-2 text-center">
            {[
              [teamA, prediction.probabilities.winA],
              ["Draw", prediction.probabilities.draw],
              [teamB, prediction.probabilities.winB],
            ].map(([label, probability]) => (
              <div key={String(label)} className="rounded-lg bg-muted p-3">
                <p className="truncate text-xs text-muted-foreground">
                  {String(label)}
                </p>
                <p className="mt-1 text-lg font-bold tabular-nums">
                  {formatPercent(Number(probability), 1)}
                </p>
              </div>
            ))}
          </div>
        </div>

        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="text-muted-foreground">Information cutoff</dt>
          <dd className="text-right">{formatKickoff(backtest.cutoffAt)}</dd>
          <dt className="text-muted-foreground">Knowledge policy</dt>
          <dd className="text-right">{humanize(backtest.knowledgeMode)}</dd>
          <dt className="text-muted-foreground">Leakage validation</dt>
          <dd className="overflow-hidden text-ellipsis text-right font-mono">
            {backtest.leakageValidationId}
          </dd>
          <dt className="text-muted-foreground">Data snapshot</dt>
          <dd className="overflow-hidden text-ellipsis text-right font-mono">
            {prediction.dataSnapshotId}
          </dd>
        </dl>

        {!evaluation ? (
          <div className="rounded-lg border border-dashed p-5 text-center">
            <EyeOff
              aria-hidden="true"
              className="mx-auto size-5 text-muted-foreground"
            />
            <p className="mt-2 font-semibold">Actual result is hidden</p>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
              Review the cutoff-safe prediction first. The official comparison
              is requested only after an explicit reveal.
            </p>
            <Button
              className="mt-4"
              variant="outline"
              disabled={reveal.isPending}
              onClick={() => reveal.mutate()}
            >
              <Eye aria-hidden="true" className="size-4" />
              {reveal.isPending ? "Revealing…" : "Reveal result and score"}
            </Button>
          </div>
        ) : (
          <div
            aria-live="polite"
            className="rounded-lg border border-success/30 bg-success/5 p-4"
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Observed result
                </p>
                <p className="mt-1 text-2xl font-black tabular-nums">
                  {scoreA !== null && scoreB !== null
                    ? `${teamA} ${scoreA}–${scoreB} ${teamB}`
                    : "Score not included in evaluation"}
                </p>
              </div>
              {typeof evaluation.metrics.outcome === "string" ? (
                <Badge variant="outline">
                  Actual: {humanize(evaluation.metrics.outcome)}
                </Badge>
              ) : null}
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
              {[
                ["Brier", metricNumber(evaluation, "brier")],
                ["Log loss", metricNumber(evaluation, "logLoss")],
                [
                  "Ranked probability",
                  metricNumber(evaluation, "rankedProbability"),
                ],
              ].map(([label, value]) => (
                <div
                  key={String(label)}
                  className="rounded-md bg-background p-2"
                >
                  <p className="text-[0.68rem] text-muted-foreground">
                    {String(label)}
                  </p>
                  <p className="mt-1 font-semibold tabular-nums">
                    {typeof value === "number"
                      ? value.toFixed(4)
                      : "Unavailable"}
                  </p>
                </div>
              ))}
            </div>
            <p className="mt-3 text-xs text-muted-foreground">
              Evaluated {formatKickoff(evaluation.evaluatedAt)} · official
              result {evaluation.officialResultId}
            </p>
          </div>
        )}
        {reveal.isError ? <DataError error={reveal.error} /> : null}
      </CardContent>
    </Card>
  );
}

export function BacktestLab() {
  const query = useQuery({
    queryKey: ["backtests", "runs"],
    queryFn: () => footballApi.backtests(),
  });

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 rounded-xl border bg-card p-4">
        <LockKeyhole aria-hidden="true" className="size-4 text-primary" />
        <div>
          <p className="text-sm font-semibold">Blind evaluation protocol</p>
          <p className="text-xs text-muted-foreground">
            Each run references an immutable prediction and leakage-validation
            record.
          </p>
        </div>
      </div>
      <BacktestCreator />
      {query.isPending ? <LoadingCards count={4} /> : null}
      {query.isError ? (
        <DataError error={query.error} retry={() => void query.refetch()} />
      ) : null}
      {query.data?.items.length === 0 ? (
        <NoData
          title="No blind backtests available"
          description="Backtests appear only after a prediction is reconstructed from pre-kickoff observations and attached to a passing leakage validation."
        />
      ) : null}
      {query.data?.items.length ? (
        <div className="grid gap-4 xl:grid-cols-2">
          {query.data.items.map((backtest) => (
            <BlindBacktestCard key={backtest.id} backtest={backtest} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
