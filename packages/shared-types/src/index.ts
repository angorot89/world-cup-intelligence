import { z } from "zod";

export const serviceHealthStatusSchema = z.enum([
  "ok",
  "degraded",
  "unavailable",
]);

export const serviceHealthSchema = z.object({
  service: z.string().min(1),
  status: serviceHealthStatusSchema,
  checkedAt: z.string().datetime({ offset: true }),
  version: z.string().min(1).optional(),
});

export const systemHealthSchema = z.object({
  status: serviceHealthStatusSchema,
  checkedAt: z.string().datetime({ offset: true }),
  services: z.array(serviceHealthSchema).min(1),
});

export const apiErrorSchema = z.object({
  code: z.string().min(1),
  message: z.string().min(1),
  requestId: z.string().min(1).optional(),
  fieldErrors: z.record(z.string(), z.array(z.string())).optional(),
});

export const apiErrorEnvelopeSchema = z.object({
  error: apiErrorSchema,
});

export const validationIssueSchema = z.object({
  location: z.array(z.union([z.string(), z.number().int()])),
  message: z.string().min(1),
  errorType: z.string().min(1),
});

/** RFC 9457-style problem response emitted by FastAPI. */
export const apiProblemSchema = z.object({
  type: z.string().min(1),
  title: z.string().min(1),
  status: z.number().int().min(400).max(599),
  detail: z.string().min(1),
  instance: z.string().min(1),
  code: z.string().min(1),
  requestId: z.string().min(1),
  errors: z.array(validationIssueSchema),
  metadata: z.record(z.string(), z.unknown()),
});

export const userRoleSchema = z.enum(["admin", "analyst", "viewer"]);

export const sessionUserSchema = z.object({
  id: z.string().min(1),
  email: z.string().email(),
  displayName: z.string().min(1).nullable(),
  isActive: z.boolean(),
  roles: z.array(userRoleSchema),
  createdAt: z.string().datetime({ offset: true }),
});

export const sessionResponseSchema = z.object({
  user: sessionUserSchema,
});

export const dataConfidenceSchema = z.enum(["high", "medium", "low", "unavailable"]);
export const matchStatusSchema = z.enum([
  "scheduled",
  "live",
  "completed",
  "postponed",
  "cancelled",
]);

export const sourceAttributionSchema = z.object({
  provider: z.string().min(1),
  sourceUrl: z.string().url(),
  fetchedAt: z.string().datetime({ offset: true }),
  rawSha256: z.string().regex(/^[a-f0-9]{64}$/),
  parserVersion: z.string().min(1),
  license: z.string().min(1).nullable(),
});

export const coverageGapSchema = z.object({
  category: z.string().min(1),
  reason: z.string().min(1),
  requiredProvider: z.string().min(1).nullable(),
});

export const teamSummarySchema = z.object({
  id: z.string().min(1),
  name: z.string().min(1),
  code: z.string().min(2).max(4).nullable(),
  confederation: z.string().min(1).nullable(),
});

export const matchSummarySchema = z.object({
  id: z.string().min(1),
  externalId: z.string().min(1),
  matchNumber: z.number().int().positive(),
  kickoffAt: z.string().datetime({ offset: true }),
  stage: z.string().min(1),
  group: z.string().min(1).nullable(),
  venue: z.string().min(1).nullable(),
  city: z.string().min(1).nullable(),
  status: matchStatusSchema,
  teamA: teamSummarySchema.nullable(),
  teamB: teamSummarySchema.nullable(),
  sourceSlotA: z.string().min(1).nullable(),
  sourceSlotB: z.string().min(1).nullable(),
  hasPublishedPrediction: z.boolean(),
  predictionConfidence: dataConfidenceSchema.nullable(),
});

export const officialResultSchema = z.object({
  scoreA: z.number().int().nonnegative(),
  scoreB: z.number().int().nonnegative(),
  penaltyScoreA: z.number().int().nonnegative().nullable(),
  penaltyScoreB: z.number().int().nonnegative().nullable(),
  winnerTeamId: z.string().min(1).nullable(),
  confirmedAt: z.string().datetime({ offset: true }),
});

export const scorelineProbabilitySchema = z.object({
  scoreA: z.number().int().nonnegative(),
  scoreB: z.number().int().nonnegative(),
  probability: z.number().min(0).max(1),
});

export const predictionComponentSchema = z.object({
  name: z.string().min(1),
  version: z.string().min(1),
  weight: z.number().min(0).max(1),
  winA: z.number().min(0).max(1),
  draw: z.number().min(0).max(1),
  winB: z.number().min(0).max(1),
  available: z.boolean(),
  unavailableReason: z.string().min(1).nullable(),
});

export const matchPredictionSchema = z.object({
  id: z.string().min(1),
  matchId: z.string().min(1),
  modelVersion: z.string().min(1),
  snapshotId: z.string().min(1),
  snapshotSha256: z.string().regex(/^[a-f0-9]{64}$/),
  cutoffAt: z.string().datetime({ offset: true }),
  createdAt: z.string().datetime({ offset: true }),
  publishedAt: z.string().datetime({ offset: true }).nullable(),
  lockedAt: z.string().datetime({ offset: true }),
  reconstructed: z.boolean(),
  seed: z.number().int().nonnegative(),
  winA: z.number().min(0).max(1),
  draw: z.number().min(0).max(1),
  winB: z.number().min(0).max(1),
  qualifyA: z.number().min(0).max(1).nullable(),
  qualifyB: z.number().min(0).max(1).nullable(),
  expectedGoalsA: z.number().nonnegative(),
  expectedGoalsB: z.number().nonnegative(),
  bothTeamsScore: z.number().min(0).max(1),
  over25: z.number().min(0).max(1),
  cleanSheetA: z.number().min(0).max(1),
  cleanSheetB: z.number().min(0).max(1),
  confidence: dataConfidenceSchema,
  dataCompleteness: z.number().min(0).max(1),
  modelDisagreement: z.number().min(0).max(1),
  scorelines: z.array(scorelineProbabilitySchema),
  components: z.array(predictionComponentSchema),
  sources: z.array(sourceAttributionSchema),
  coverageGaps: z.array(coverageGapSchema),
  explanation: z.string().min(1),
});

export const matchDetailSchema = matchSummarySchema.extend({
  neutralVenue: z.boolean(),
  prediction: matchPredictionSchema.nullable(),
  result: officialResultSchema.nullable(),
  sources: z.array(sourceAttributionSchema),
  coverageGaps: z.array(coverageGapSchema),
});

export const providerHealthSchema = z.object({
  id: z.string().min(1),
  name: z.string().min(1),
  category: z.string().min(1),
  enabled: z.boolean(),
  status: z.enum(["healthy", "degraded", "unavailable", "never_synced"]),
  lastAttemptAt: z.string().datetime({ offset: true }).nullable(),
  lastSuccessAt: z.string().datetime({ offset: true }).nullable(),
  lastRawSha256: z.string().regex(/^[a-f0-9]{64}$/).nullable(),
  recordCount: z.number().int().nonnegative(),
  message: z.string().min(1).nullable(),
});

export const advancementProbabilitySchema = z.object({
  team: teamSummarySchema,
  roundOf32: z.number().min(0).max(1),
  roundOf16: z.number().min(0).max(1),
  quarterfinal: z.number().min(0).max(1),
  semifinal: z.number().min(0).max(1),
  final: z.number().min(0).max(1),
  third: z.number().min(0).max(1),
  champion: z.number().min(0).max(1),
});

export const tournamentSimulationSchema = z.object({
  id: z.string().min(1),
  tournamentId: z.string().min(1),
  iterations: z.number().int().positive(),
  seed: z.number().int().nonnegative(),
  engineVersion: z.string().min(1),
  stateSnapshotSha256: z.string().regex(/^[a-f0-9]{64}$/),
  completedResultsLocked: z.boolean(),
  createdAt: z.string().datetime({ offset: true }),
  probabilities: z.array(advancementProbabilitySchema),
});

export const leakageValidationSchema = z.object({
  passed: z.boolean(),
  cutoffAt: z.string().datetime({ offset: true }),
  policy: z.enum(["strict-observed", "reconstructed-public"]),
  checkedObservationCount: z.number().int().nonnegative(),
  maximumSourceEventAt: z.string().datetime({ offset: true }).nullable(),
  maximumPublishedAt: z.string().datetime({ offset: true }).nullable(),
  violations: z.array(z.string()),
});

export const evaluationMetricsSchema = z.object({
  outcomeCorrect: z.boolean(),
  exactScoreCorrect: z.boolean(),
  brierScore: z.number().nonnegative(),
  logLoss: z.number().nonnegative(),
  rankedProbabilityScore: z.number().nonnegative(),
  probabilityAssignedToActual: z.number().min(0).max(1),
  expectedGoalsAbsoluteError: z.number().nonnegative(),
});

export const backtestSchema = z.object({
  id: z.string().min(1),
  match: matchSummarySchema,
  prediction: matchPredictionSchema,
  leakage: leakageValidationSchema,
  state: z.enum(["locked", "revealed"]),
  result: officialResultSchema.nullable(),
  evaluation: evaluationMetricsSchema.nullable(),
  createdAt: z.string().datetime({ offset: true }),
  revealedAt: z.string().datetime({ offset: true }).nullable(),
});

export const paginatedMatchesSchema = z.object({
  items: z.array(matchSummarySchema),
  total: z.number().int().nonnegative(),
  page: z.number().int().positive(),
  pageSize: z.number().int().positive(),
});

export type ServiceHealthStatus = z.infer<typeof serviceHealthStatusSchema>;
export type ServiceHealth = z.infer<typeof serviceHealthSchema>;
export type SystemHealth = z.infer<typeof systemHealthSchema>;
export type ApiError = z.infer<typeof apiErrorSchema>;
export type ApiErrorEnvelope = z.infer<typeof apiErrorEnvelopeSchema>;
export type ValidationIssue = z.infer<typeof validationIssueSchema>;
export type ApiProblem = z.infer<typeof apiProblemSchema>;
export type UserRole = z.infer<typeof userRoleSchema>;
export type SessionUser = z.infer<typeof sessionUserSchema>;
export type SessionResponse = z.infer<typeof sessionResponseSchema>;
export type DataConfidence = z.infer<typeof dataConfidenceSchema>;
export type MatchStatus = z.infer<typeof matchStatusSchema>;
export type SourceAttribution = z.infer<typeof sourceAttributionSchema>;
export type CoverageGap = z.infer<typeof coverageGapSchema>;
export type TeamSummary = z.infer<typeof teamSummarySchema>;
export type MatchSummary = z.infer<typeof matchSummarySchema>;
export type OfficialResult = z.infer<typeof officialResultSchema>;
export type ScorelineProbability = z.infer<typeof scorelineProbabilitySchema>;
export type PredictionComponent = z.infer<typeof predictionComponentSchema>;
export type MatchPrediction = z.infer<typeof matchPredictionSchema>;
export type MatchDetail = z.infer<typeof matchDetailSchema>;
export type ProviderHealth = z.infer<typeof providerHealthSchema>;
export type AdvancementProbability = z.infer<typeof advancementProbabilitySchema>;
export type TournamentSimulation = z.infer<typeof tournamentSimulationSchema>;
export type LeakageValidation = z.infer<typeof leakageValidationSchema>;
export type EvaluationMetrics = z.infer<typeof evaluationMetricsSchema>;
export type Backtest = z.infer<typeof backtestSchema>;
export type PaginatedMatches = z.infer<typeof paginatedMatchesSchema>;
