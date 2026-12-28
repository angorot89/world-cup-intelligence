import { z } from "zod";

export const PLAYBACK_SPEEDS = [1, 2, 5, 10] as const;
export const playbackSpeedSchema = z.union([
  z.literal(1),
  z.literal(2),
  z.literal(5),
  z.literal(10),
]);

export const playbackStatusSchema = z.enum([
  "idle",
  "playing",
  "paused",
  "ended",
]);

export const simulationModeSchema = z.enum([
  "natural",
  "representative",
  "upset",
  "custom",
]);

export const simulationSeedSchema = z.number().int().min(0).max(2_147_483_647);

export const pitchCoordinateSchema = z.object({
  x: z.number().min(0).max(100),
  y: z.number().min(0).max(100),
});

export const simulationEventTypeSchema = z.enum([
  "kickoff",
  "pass",
  "carry",
  "dribble",
  "tackle",
  "interception",
  "clearance",
  "turnover",
  "foul",
  "offside",
  "corner",
  "free_kick",
  "penalty",
  "shot",
  "save",
  "goal",
  "yellow_card",
  "red_card",
  "injury",
  "substitution",
  "tactical_change",
  "period_end",
]);

export const simulationEventSchema = z.object({
  eventId: z.string().min(1),
  simulationId: z.string().min(1),
  matchSecond: z.number().int().nonnegative(),
  eventType: simulationEventTypeSchema,
  actingTeamId: z.string().min(1),
  actingPlayerId: z.string().min(1).optional(),
  secondaryPlayerId: z.string().min(1).optional(),
  start: pitchCoordinateSchema.optional(),
  end: pitchCoordinateSchema.optional(),
  durationMs: z.number().int().nonnegative(),
  outcome: z.string().min(1),
  expectedGoals: z.number().min(0).max(1).optional(),
  scoreAfter: z.object({
    teamA: z.number().int().nonnegative(),
    teamB: z.number().int().nonnegative(),
  }),
  commentaryToken: z.string().min(1).optional(),
  importance: z.enum(["routine", "notable", "major"]),
});

export type PlaybackSpeed = z.infer<typeof playbackSpeedSchema>;
export type PlaybackStatus = z.infer<typeof playbackStatusSchema>;
export type SimulationMode = z.infer<typeof simulationModeSchema>;
export type SimulationSeed = z.infer<typeof simulationSeedSchema>;
export type PitchCoordinate = z.infer<typeof pitchCoordinateSchema>;
export type SimulationEventType = z.infer<typeof simulationEventTypeSchema>;
export type SimulationEvent = z.infer<typeof simulationEventSchema>;
