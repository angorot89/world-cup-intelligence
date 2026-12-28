import type { ReplayEvent } from "@/lib/api/client";

export function timelineDuration(events: ReplayEvent[]): number {
  return events.reduce(
    (maximum, event) =>
      Math.max(
        maximum,
        event.matchSecond + Math.ceil(event.durationMs / 1_000),
      ),
    0,
  );
}

export function eventAt(
  events: ReplayEvent[],
  second: number,
): ReplayEvent | null {
  let active: ReplayEvent | null = null;
  for (const event of events) {
    if (event.matchSecond > second) break;
    active = event;
  }
  return active;
}

export function eventProgress(
  event: ReplayEvent | null,
  second: number,
): number {
  if (!event || event.durationMs <= 0) return 1;
  return Math.min(
    1,
    Math.max(0, (second - event.matchSecond) / (event.durationMs / 1_000)),
  );
}

export function coordinateAt(
  start: { x: number; y: number } | undefined,
  end: { x: number; y: number } | undefined,
  progress: number,
): { x: number; y: number } | null {
  if (!start && !end) return null;
  if (!start) return end ?? null;
  if (!end) return start;
  return {
    x: start.x + (end.x - start.x) * progress,
    y: start.y + (end.y - start.y) * progress,
  };
}
