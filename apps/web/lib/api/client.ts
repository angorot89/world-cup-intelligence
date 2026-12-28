import {
  apiErrorEnvelopeSchema,
  apiProblemSchema,
} from "@world-cup/shared-types";
import { z } from "zod";

const API_ROOT = "/api/v1";

export class ApiClientError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly requestId?: string,
  ) {
    super(message);
    this.name = "ApiClientError";
  }
}

function csrfToken(): string | undefined {
  if (typeof document === "undefined") return undefined;
  const prefix = "wc_csrf=";
  const item = document.cookie
    .split(";")
    .map((value) => value.trim())
    .find((value) => value.startsWith(prefix));
  return item ? decodeURIComponent(item.slice(prefix.length)) : undefined;
}

async function request<T>(
  pathname: string,
  schema: z.ZodType<T>,
  init?: RequestInit,
): Promise<T> {
  const mutating =
    init?.method !== undefined && !["GET", "HEAD"].includes(init.method);
  const csrf = mutating ? csrfToken() : undefined;
  const response = await fetch(`${API_ROOT}${pathname}`, {
    ...init,
    cache: "no-store",
    headers: {
      accept: "application/json",
      ...(init?.body ? { "content-type": "application/json" } : {}),
      ...(mutating ? { "idempotency-key": crypto.randomUUID() } : {}),
      ...(csrf ? { "x-csrf-token": csrf } : {}),
      ...init?.headers,
    },
  });

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new ApiClientError(
      "The API returned an unreadable response.",
      response.status,
      "invalid_api_response",
      response.headers.get("x-request-id") ?? undefined,
    );
  }

  if (!response.ok) {
    const problem = apiProblemSchema.safeParse(payload);
    if (problem.success) {
      throw new ApiClientError(
        problem.data.detail,
        response.status,
        problem.data.code,
        problem.data.requestId,
      );
    }
    const envelope = apiErrorEnvelopeSchema.safeParse(payload);
    if (envelope.success) {
      throw new ApiClientError(
        envelope.data.error.message,
        response.status,
        envelope.data.error.code,
        envelope.data.error.requestId,
      );
    }
    throw new ApiClientError(
      `The API request failed with status ${response.status}.`,
      response.status,
      "api_request_failed",
    );
  }

  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    throw new ApiClientError(
      "The API response did not match the published contract.",
      502,
      "api_contract_mismatch",
      response.headers.get("x-request-id") ?? undefined,
    );
  }
  return parsed.data;
}

async function optionalRequest<T>(
  pathname: string,
  schema: z.ZodType<T>,
): Promise<T | null> {
  try {
    return await request(pathname, schema);
  } catch (error) {
    if (error instanceof ApiClientError && [404, 409].includes(error.status))
      return null;
    throw error;
  }
}

const teamWireSchema = z.object({
  id: z.string().min(1),
  name: z.string().min(1),
  shortName: z.string().min(1).nullable().optional(),
  fifaCode: z.string().min(2).max(4).nullable().optional(),
  confederation: z.string().min(1).nullable().optional(),
});

const scoreWireSchema = z.object({
  scoreAFinal: z.number().int().nonnegative(),
  scoreBFinal: z.number().int().nonnegative(),
  scoreA90: z.number().int().nonnegative().nullable(),
  scoreB90: z.number().int().nonnegative().nullable(),
  scoreAExtraTime: z.number().int().nonnegative().nullable(),
  scoreBExtraTime: z.number().int().nonnegative().nullable(),
  scoreAPenalties: z.number().int().nonnegative().nullable(),
  scoreBPenalties: z.number().int().nonnegative().nullable(),
  providerResultType: z.number().int().nullable(),
  confirmedAt: z.string().datetime({ offset: true }),
});

const matchWireSchema = z.object({
  id: z.string().min(1),
  tournamentId: z.string().min(1),
  stageId: z.string().min(1),
  groupId: z.string().min(1).nullable(),
  kickoffAt: z.string().datetime({ offset: true }),
  status: z.string().min(1),
  roundLabel: z.string().min(1).nullable(),
  neutralVenue: z.boolean(),
  teamA: teamWireSchema.nullable(),
  teamB: teamWireSchema.nullable(),
  sourceSlotA: z.string().min(1).nullable(),
  sourceSlotB: z.string().min(1).nullable(),
  score: scoreWireSchema.nullable(),
});

const matchDetailWireSchema = matchWireSchema.extend({
  tournament: z.object({
    id: z.string().min(1),
    name: z.string().min(1),
    edition: z.string().min(1),
    status: z.string().min(1),
    startAt: z.string().datetime({ offset: true }).nullable(),
    endAt: z.string().datetime({ offset: true }).nullable(),
  }),
  stageCode: z.string().min(1),
  stageName: z.string().min(1),
  groupCode: z.string().min(1).nullable(),
  venueName: z.string().min(1).nullable(),
  venueCity: z.string().min(1).nullable(),
});

const matchListWireSchema = z.object({
  items: z.array(matchWireSchema),
  total: z.number().int().nonnegative(),
  page: z.number().int().positive(),
  pageSize: z.number().int().positive(),
});

const probabilityTripleSchema = z.object({
  winA: z.number().min(0).max(1),
  draw: z.number().min(0).max(1),
  winB: z.number().min(0).max(1),
});

const scorelineSchema = z.object({
  scoreA: z.number().int().nonnegative(),
  scoreB: z.number().int().nonnegative(),
  probability: z.number().min(0).max(1),
});

const predictionWireSchema = z.object({
  id: z.string().min(1),
  matchId: z.string().min(1),
  dataSnapshotId: z.string().min(1),
  featureSnapshotId: z.string().min(1),
  modelVersionId: z.string().min(1),
  leakageValidationId: z.string().min(1),
  cutoffAt: z.string().datetime({ offset: true }),
  knowledgeMode: z.string().min(1),
  seed: z.number().int().nonnegative(),
  probabilities: probabilityTripleSchema,
  qualifyA: z.number().min(0).max(1).nullable(),
  qualifyB: z.number().min(0).max(1).nullable(),
  expectedGoalsA: z.number().nonnegative(),
  expectedGoalsB: z.number().nonnegative(),
  bothTeamsScore: z.number().min(0).max(1),
  over25: z.number().min(0).max(1),
  cleanSheetA: z.number().min(0).max(1),
  cleanSheetB: z.number().min(0).max(1),
  scorelineDistribution: z.array(scorelineSchema),
  componentOutputs: z.array(z.record(z.string(), z.unknown())),
  confidence: z.string().min(1),
  dataCompleteness: z.number().min(0).max(1),
  modelDisagreement: z.number().min(0).max(1),
  coverageGaps: z.array(z.record(z.string(), z.unknown())),
  explanation: z.string().min(1),
  configurationSha256: z.string().min(1),
  codeRevision: z.string().min(1),
  lockedAt: z.string().datetime({ offset: true }),
  createdAt: z.string().datetime({ offset: true }),
  publicationRevision: z.number().int().positive().nullable(),
  publishedAt: z.string().datetime({ offset: true }).nullable(),
});

const sourceWireSchema = z.object({
  observationId: z.string().min(1),
  providerKey: z.string().min(1),
  providerName: z.string().min(1),
  sourceName: z.string().min(1),
  factType: z.string().min(1),
  publishedAt: z.string().datetime({ offset: true }).nullable(),
  firstObservedAt: z.string().datetime({ offset: true }),
  fetchedAt: z.string().datetime({ offset: true }),
  confidence: z.number().min(0).max(1),
  attribution: z.string().min(1).nullable(),
  rawSha256: z.string().min(1),
});

const sourcesWireSchema = z.object({
  matchId: z.string().min(1),
  items: z.array(sourceWireSchema),
  total: z.number().int().nonnegative(),
});

export type ProductTeam = z.infer<typeof teamWireSchema>;
export type MatchScore = z.infer<typeof scoreWireSchema>;
export type CatalogMatch = z.infer<typeof matchWireSchema>;
export type CatalogMatchDetail = z.infer<typeof matchDetailWireSchema>;
export type ProductPrediction = z.infer<typeof predictionWireSchema>;
export type ProductSource = z.infer<typeof sourceWireSchema>;

export interface MatchIntelligence {
  match: CatalogMatchDetail;
  prediction: ProductPrediction | null;
  sources: ProductSource[];
}

export interface MatchFilters {
  page?: number;
  pageSize?: number;
  search?: string;
  stage?: string;
  status?: string;
  scope?: "current" | "historical";
}

async function matches(filters: MatchFilters = {}) {
  const params = new URLSearchParams();
  params.set("page", String(filters.page ?? 1));
  params.set("pageSize", String(filters.pageSize ?? 25));
  if (filters.status) params.set("status", filters.status);
  if (filters.scope === "historical")
    params.set("before", new Date().toISOString());
  const page = await request(`/matches?${params}`, matchListWireSchema);
  const search = filters.search?.trim().toLowerCase();
  const stage = filters.stage?.trim().toLowerCase();
  const items = page.items.filter((match) => {
    const searchable = [
      match.teamA?.name,
      match.teamB?.name,
      match.sourceSlotA,
      match.sourceSlotB,
      match.roundLabel,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return (
      (!search || searchable.includes(search)) &&
      (!stage || match.roundLabel?.toLowerCase().includes(stage))
    );
  });
  return { ...page, items };
}

async function match(id: string): Promise<MatchIntelligence> {
  const encoded = encodeURIComponent(id);
  const [detail, prediction, sources] = await Promise.all([
    request(`/matches/${encoded}`, matchDetailWireSchema),
    optionalRequest(`/matches/${encoded}/prediction`, predictionWireSchema),
    request(`/matches/${encoded}/sources`, sourcesWireSchema),
  ]);
  return { match: detail, prediction, sources: sources.items };
}

const candidateSchema = z.object({
  id: z.string().min(1),
  tournamentId: z.string().min(1),
  kickoffAt: z.string().datetime({ offset: true }),
  roundLabel: z.string().min(1).nullable(),
  teamA: teamWireSchema.nullable(),
  teamB: teamWireSchema.nullable(),
  predictionAvailable: z.boolean(),
});

const backtestWireSchema = z.object({
  id: z.string().min(1),
  matchId: z.string().min(1),
  prediction: predictionWireSchema,
  leakageValidationId: z.string().min(1),
  cutoffAt: z.string().datetime({ offset: true }),
  knowledgeMode: z.string().min(1),
  state: z.enum(["locked", "revealed"]),
  createdAt: z.string().datetime({ offset: true }),
  revealedAt: z.string().datetime({ offset: true }).nullable(),
});

const backtestListWireSchema = z.object({
  items: z.array(backtestWireSchema),
  total: z.number().int().nonnegative(),
  page: z.number().int().positive(),
  pageSize: z.number().int().positive(),
});

const candidateListSchema = z.object({
  items: z.array(candidateSchema),
  total: z.number().int().nonnegative(),
  page: z.number().int().positive(),
  pageSize: z.number().int().positive(),
});

const evaluationSchema = z.object({
  backtestId: z.string().min(1),
  officialResultId: z.string().min(1),
  metrics: z.record(z.string(), z.unknown()),
  evaluatedAt: z.string().datetime({ offset: true }),
});

export type ProductBacktest = z.infer<typeof backtestWireSchema> & {
  match: z.infer<typeof candidateSchema> | null;
};
export type ProductBacktestCandidate = z.infer<typeof candidateSchema>;
export type ProductEvaluation = z.infer<typeof evaluationSchema>;

export interface CreateBacktestInput {
  matchId: string;
  cutoffAt?: string;
  knowledgeMode: "reconstructed";
  seed: number;
}

async function backtestCandidates(page = 1, pageSize = 100) {
  return request(
    `/backtests/matches?page=${page}&pageSize=${pageSize}`,
    candidateListSchema,
  );
}

async function backtests(page = 1, pageSize = 50) {
  const [records, candidates] = await Promise.all([
    request(
      `/backtests?page=${page}&pageSize=${pageSize}`,
      backtestListWireSchema,
    ),
    backtestCandidates(),
  ]);
  const byMatch = new Map(candidates.items.map((item) => [item.id, item]));
  return {
    ...records,
    items: records.items.map((item) => ({
      ...item,
      match: byMatch.get(item.matchId) ?? null,
    })),
  };
}

const currentTournamentSchema = z.object({
  id: z.string().min(1),
  name: z.string().min(1),
  edition: z.string().min(1),
  status: z.string().min(1),
  startAt: z.string().datetime({ offset: true }).nullable(),
  endAt: z.string().datetime({ offset: true }).nullable(),
});

const tournamentProbabilitySchema = z.object({
  team: teamWireSchema,
  roundOf32: z.number().min(0).max(1),
  roundOf16: z.number().min(0).max(1),
  quarterfinal: z.number().min(0).max(1),
  semifinal: z.number().min(0).max(1),
  final: z.number().min(0).max(1),
  thirdPlace: z.number().min(0).max(1),
  champion: z.number().min(0).max(1),
  groupPositionProbabilities: z.record(z.string(), z.number().min(0).max(1)),
});

const tournamentProbabilitiesSchema = z.object({
  tournamentId: z.string().min(1),
  simulationId: z.string().min(1),
  seed: z.number().int().nonnegative(),
  iterations: z.number().int().positive(),
  stateSnapshotSha256: z.string().min(1),
  createdAt: z.string().datetime({ offset: true }),
  teams: z.array(tournamentProbabilitySchema),
});

const tournamentBracketSchema = z.object({
  tournamentId: z.string().min(1),
  rounds: z.record(
    z.string(),
    z.array(
      z.object({
        match: matchWireSchema,
        slots: z.array(
          z.object({
            side: z.string().min(1),
            sourceSlot: z.string().min(1),
            resolvedTeam: teamWireSchema.nullable(),
            resolvedAt: z.string().datetime({ offset: true }).nullable(),
          }),
        ),
      }),
    ),
  ),
});

const jobAcceptedSchema = z.object({
  jobId: z.string().min(1),
  status: z.string().min(1),
  statusUrl: z.string().min(1),
  streamUrl: z.string().min(1).nullable().optional(),
});

export type CurrentTournament = z.infer<typeof currentTournamentSchema>;
export type TournamentProbabilities = z.infer<
  typeof tournamentProbabilitiesSchema
>;
export type AdvancementProbability = z.infer<
  typeof tournamentProbabilitySchema
>;
export type TournamentBracket = z.infer<typeof tournamentBracketSchema>;
export type JobAccepted = z.infer<typeof jobAcceptedSchema>;

const providerSchema = z.object({
  id: z.string().min(1),
  key: z.string().min(1),
  displayName: z.string().min(1),
  kind: z.string().min(1),
  priority: z.number().int(),
  environmentScope: z.string().min(1),
  enabled: z.boolean(),
  capabilities: z.record(z.string(), z.unknown()),
  licenseName: z.string().min(1),
  licenseUrl: z.string().url().nullable(),
  attribution: z.string().min(1).nullable(),
  adapterVersion: z.string().min(1),
  adminDisabledAt: z.string().datetime({ offset: true }).nullable(),
  adminDisabledReason: z.string().min(1).nullable(),
  latestHealthStatus: z.string().min(1).nullable(),
  latestHealthCheckedAt: z.string().datetime({ offset: true }).nullable(),
});

const providerListSchema = z.object({
  items: z.array(providerSchema),
  total: z.number().int().nonnegative(),
  page: z.number().int().positive(),
  pageSize: z.number().int().positive(),
});

export type ProductProvider = z.infer<typeof providerSchema>;

const coordinateSchema = z.object({ x: z.number(), y: z.number() });
const playerStateSchema = z.object({
  playerId: z.string().min(1),
  teamId: z.string().min(1),
  shirtNumber: z.number().int().positive(),
  role: z.string().min(1),
  position: coordinateSchema,
  fatigue: z.number().min(0).max(1),
  yellowCards: z.number().int().nonnegative(),
});

const eventWireSchema = z.object({
  id: z.string().min(1),
  sequence: z.number().int().nonnegative(),
  eventKey: z.string().min(1),
  matchSecond: z.number().int().nonnegative(),
  eventType: z.string().min(1),
  actingTeamKey: z.string().min(1).nullable(),
  actingPlayerKey: z.string().min(1).nullable(),
  secondaryPlayerKey: z.string().min(1).nullable(),
  start: coordinateSchema.nullable(),
  end: coordinateSchema.nullable(),
  ballStart: coordinateSchema.nullable(),
  ballEnd: coordinateSchema.nullable(),
  durationMs: z.number().int().nonnegative(),
  outcome: z.string().min(1),
  xg: z.number().min(0).max(1).nullable(),
  scoreA: z.number().int().nonnegative(),
  scoreB: z.number().int().nonnegative(),
  commentaryToken: z.string().min(1).nullable(),
  importance: z.string().min(1),
  playerStates: z.array(playerStateSchema),
});

const aggregatePredictionSchema = z.object({
  predictionId: z.string().min(1),
  probabilities: probabilityTripleSchema,
  expectedGoalsA: z.number().nonnegative(),
  expectedGoalsB: z.number().nonnegative(),
  confidence: z.string().min(1),
});

const simulationWireSchema = z.object({
  id: z.string().min(1),
  matchId: z.string().min(1).nullable(),
  tournamentId: z.string().min(1).nullable(),
  predictionId: z.string().min(1).nullable(),
  runType: z.string().min(1),
  mode: z.string().min(1),
  seed: z.number().int().nonnegative(),
  iterations: z.number().int().positive(),
  engineVersion: z.string().min(1),
  status: z.string().min(1),
  scoreA: z.number().int().nonnegative().nullable(),
  scoreB: z.number().int().nonnegative().nullable(),
  events: z.array(eventWireSchema),
  statistics: z.array(
    z.object({
      teamKey: z.string().min(1),
      statistics: z.record(z.string(), z.unknown()),
    }),
  ),
  aggregatePrediction: aggregatePredictionSchema.nullable(),
  result: z.record(z.string(), z.unknown()).nullable(),
  errorDetail: z.string().min(1).nullable(),
  createdAt: z.string().datetime({ offset: true }),
  startedAt: z.string().datetime({ offset: true }).nullable(),
  completedAt: z.string().datetime({ offset: true }).nullable(),
});

export interface ReplayEvent {
  eventId: string;
  simulationId: string;
  sequence: number;
  matchSecond: number;
  eventType: string;
  actingTeamId: string | null;
  actingPlayerId: string | null;
  secondaryPlayerId: string | null;
  start?: { x: number; y: number };
  end?: { x: number; y: number };
  ballStart?: { x: number; y: number };
  ballEnd?: { x: number; y: number };
  durationMs: number;
  outcome: string;
  expectedGoals?: number;
  scoreAfter: { teamA: number; teamB: number };
  commentaryToken?: string;
  importance: string;
  playerStates: z.infer<typeof playerStateSchema>[];
}

export interface SimulationStatistics {
  teamId: string;
  possessionSeconds: number | undefined;
  passesAttempted: number | undefined;
  passesCompleted: number | undefined;
  shots: number | undefined;
  shotsOnTarget: number | undefined;
  expectedGoals: number | undefined;
  goals: number | undefined;
  fouls: number | undefined;
  yellowCards: number | undefined;
  redCards: number | undefined;
  corners: number | undefined;
  substitutions: number | undefined;
}

export interface DetailedSimulation {
  id: string;
  matchId: string | null;
  predictionId: string | null;
  mode: string;
  seed: number;
  engineVersion: string;
  status: string;
  scoreA: number | null;
  scoreB: number | null;
  teamA: ProductTeam | null;
  teamB: ProductTeam | null;
  events: ReplayEvent[];
  statistics: SimulationStatistics[];
  aggregatePrediction: z.infer<typeof aggregatePredictionSchema> | null;
  errorDetail: string | null;
}

function optionalNumber(
  record: Record<string, unknown>,
  ...keys: string[]
): number | undefined {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "number" && Number.isFinite(value)) return value;
  }
  return undefined;
}

function normalizeSimulation(
  simulation: z.infer<typeof simulationWireSchema>,
  matchDetail: CatalogMatchDetail | null,
): DetailedSimulation {
  return {
    id: simulation.id,
    matchId: simulation.matchId,
    predictionId: simulation.predictionId,
    mode: simulation.mode,
    seed: simulation.seed,
    engineVersion: simulation.engineVersion,
    status: simulation.status,
    scoreA: simulation.scoreA,
    scoreB: simulation.scoreB,
    teamA: matchDetail?.teamA ?? null,
    teamB: matchDetail?.teamB ?? null,
    events: simulation.events.map((event) => ({
      eventId: event.eventKey,
      simulationId: simulation.id,
      sequence: event.sequence,
      matchSecond: event.matchSecond,
      eventType: event.eventType,
      actingTeamId: event.actingTeamKey,
      actingPlayerId: event.actingPlayerKey,
      secondaryPlayerId: event.secondaryPlayerKey,
      ...(event.start ? { start: event.start } : {}),
      ...(event.end ? { end: event.end } : {}),
      ...(event.ballStart ? { ballStart: event.ballStart } : {}),
      ...(event.ballEnd ? { ballEnd: event.ballEnd } : {}),
      durationMs: event.durationMs,
      outcome: event.outcome,
      ...(event.xg !== null ? { expectedGoals: event.xg } : {}),
      scoreAfter: { teamA: event.scoreA, teamB: event.scoreB },
      ...(event.commentaryToken
        ? { commentaryToken: event.commentaryToken }
        : {}),
      importance: event.importance,
      playerStates: event.playerStates,
    })),
    statistics: simulation.statistics.map(({ teamKey, statistics }) => ({
      teamId: teamKey,
      possessionSeconds: optionalNumber(
        statistics,
        "possession_seconds",
        "possessionSeconds",
      ),
      passesAttempted: optionalNumber(
        statistics,
        "passes_attempted",
        "passesAttempted",
      ),
      passesCompleted: optionalNumber(
        statistics,
        "passes_completed",
        "passesCompleted",
      ),
      shots: optionalNumber(statistics, "shots"),
      shotsOnTarget: optionalNumber(
        statistics,
        "shots_on_target",
        "shotsOnTarget",
      ),
      expectedGoals: optionalNumber(
        statistics,
        "expected_goals",
        "expectedGoals",
      ),
      goals: optionalNumber(statistics, "goals"),
      fouls: optionalNumber(statistics, "fouls"),
      yellowCards: optionalNumber(statistics, "yellow_cards", "yellowCards"),
      redCards: optionalNumber(statistics, "red_cards", "redCards"),
      corners: optionalNumber(statistics, "corners"),
      substitutions: optionalNumber(statistics, "substitutions"),
    })),
    aggregatePrediction: simulation.aggregatePrediction,
    errorDetail: simulation.errorDetail,
  };
}

async function simulation(id: string): Promise<DetailedSimulation> {
  const raw = await request(
    `/simulations/${encodeURIComponent(id)}`,
    simulationWireSchema,
  );
  const matchDetail = raw.matchId
    ? await optionalRequest(
        `/matches/${encodeURIComponent(raw.matchId)}`,
        matchDetailWireSchema,
      )
    : null;
  return normalizeSimulation(raw, matchDetail);
}

export const footballApi = {
  matches,
  match,
  backtests,
  backtestCandidates,
  createBacktest: (input: CreateBacktestInput) =>
    request("/backtests", backtestWireSchema, {
      method: "POST",
      body: JSON.stringify(input),
    }),
  revealBacktest: (id: string) =>
    request(`/backtests/${encodeURIComponent(id)}/reveal`, evaluationSchema, {
      method: "POST",
    }),
  providers: async () =>
    (await request("/admin/providers", providerListSchema)).items,
  currentTournament: () =>
    request("/tournaments/current", currentTournamentSchema),
  tournamentProbabilities: (tournamentId: string) =>
    request(
      `/tournaments/${encodeURIComponent(tournamentId)}/probabilities`,
      tournamentProbabilitiesSchema,
    ),
  tournamentBracket: (tournamentId: string) =>
    request(
      `/tournaments/${encodeURIComponent(tournamentId)}/bracket`,
      tournamentBracketSchema,
    ),
  simulateTournament: (
    tournamentId: string,
    iterations: number,
    seed: number,
  ) =>
    request(
      `/tournaments/${encodeURIComponent(tournamentId)}/simulate`,
      jobAcceptedSchema,
      {
        method: "POST",
        body: JSON.stringify({ iterations, seed }),
      },
    ),
  simulation,
  createMatchSimulation: (
    matchId: string,
    mode: "natural" | "representative" | "upset" | "custom",
    seed: number,
  ) =>
    request(
      `/matches/${encodeURIComponent(matchId)}/simulations`,
      jobAcceptedSchema,
      {
        method: "POST",
        body: JSON.stringify({ mode, seed }),
      },
    ),
};
