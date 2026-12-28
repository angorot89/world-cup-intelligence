import { beforeEach, describe, expect, test } from "vitest";

import { useSimulationPlayerStore } from "@/stores/simulation-player-store";

describe("simulation player store", () => {
  beforeEach(() => {
    useSimulationPlayerStore.getState().reset();
  });

  test("loads, plays, pauses, and clamps timeline seeks", () => {
    const store = useSimulationPlayerStore.getState();
    store.loadTimeline(5_400, 846_291);
    useSimulationPlayerStore.getState().play();
    useSimulationPlayerStore.getState().seek(6_000);

    expect(useSimulationPlayerStore.getState()).toMatchObject({
      currentSecond: 5_400,
      durationSeconds: 5_400,
      seed: 846_291,
      status: "ended",
    });

    useSimulationPlayerStore.getState().seek(1_200);
    useSimulationPlayerStore.getState().play();
    useSimulationPlayerStore.getState().pause();
    expect(useSimulationPlayerStore.getState().status).toBe("paused");
  });

  test("restarts with the same seed and resets transient selection", () => {
    const store = useSimulationPlayerStore.getState();
    store.loadTimeline(5_400, 42);
    useSimulationPlayerStore.getState().selectEvent("event-12");
    useSimulationPlayerStore.getState().seek(900);
    useSimulationPlayerStore.getState().restartSameSeed();

    expect(useSimulationPlayerStore.getState()).toMatchObject({
      currentSecond: 0,
      seed: 42,
      selectedEventId: null,
      status: "idle",
    });
  });
});
