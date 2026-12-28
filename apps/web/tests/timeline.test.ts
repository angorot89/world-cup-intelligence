import { describe, expect, test } from "vitest";

import type { ReplayEvent } from "@/lib/api/client";
import {
  coordinateAt,
  eventAt,
  eventProgress,
  timelineDuration,
} from "@/features/watch/timeline";

const events = [
  {
    eventId: "event-1",
    simulationId: "simulation-1",
    sequence: 0,
    matchSecond: 0,
    eventType: "kickoff",
    actingTeamId: "team-a",
    actingPlayerId: null,
    secondaryPlayerId: null,
    start: { x: 50, y: 50 },
    end: { x: 60, y: 50 },
    durationMs: 2_000,
    outcome: "complete",
    scoreAfter: { teamA: 0, teamB: 0 },
    importance: "routine",
    playerStates: [],
  },
  {
    eventId: "event-2",
    simulationId: "simulation-1",
    sequence: 1,
    matchSecond: 120,
    eventType: "shot",
    actingTeamId: "team-b",
    actingPlayerId: null,
    secondaryPlayerId: null,
    start: { x: 80, y: 40 },
    end: { x: 100, y: 50 },
    durationMs: 3_000,
    outcome: "saved",
    scoreAfter: { teamA: 0, teamB: 0 },
    importance: "notable",
    playerStates: [],
  },
] satisfies ReplayEvent[];

describe("simulation timeline", () => {
  test("selects the latest structured event without inventing intermediate events", () => {
    expect(eventAt(events, 0)?.eventId).toBe("event-1");
    expect(eventAt(events, 119)?.eventId).toBe("event-1");
    expect(eventAt(events, 120)?.eventId).toBe("event-2");
    expect(eventAt(events, -1)).toBeNull();
  });

  test("derives duration and bounded interpolation from supplied timestamps", () => {
    expect(timelineDuration(events)).toBe(123);
    expect(eventProgress(events[1]!, 121.5)).toBe(0.5);
    expect(coordinateAt(events[1]!.start, events[1]!.end, 0.5)).toEqual({
      x: 90,
      y: 45,
    });
  });
});
