import {
  PLAYBACK_SPEEDS,
  type PlaybackSpeed,
  type PlaybackStatus,
  type SimulationSeed,
} from "@world-cup/simulation-contracts";
import { create } from "zustand";

export interface SimulationPlayerState {
  status: PlaybackStatus;
  currentSecond: number;
  durationSeconds: number;
  speed: PlaybackSpeed;
  seed: SimulationSeed | null;
  selectedEventId: string | null;
  showCommentary: boolean;
  showNames: boolean;
  showTacticalZones: boolean;
  showTrails: boolean;
}

interface SimulationPlayerActions {
  loadTimeline: (durationSeconds: number, seed: SimulationSeed) => void;
  play: () => void;
  pause: () => void;
  seek: (second: number) => void;
  setSpeed: (speed: PlaybackSpeed) => void;
  selectEvent: (eventId: string | null) => void;
  toggleCommentary: () => void;
  toggleNames: () => void;
  toggleTacticalZones: () => void;
  toggleTrails: () => void;
  restartSameSeed: () => void;
  reset: () => void;
}

export type SimulationPlayerStore = SimulationPlayerState &
  SimulationPlayerActions;

export const initialSimulationPlayerState: SimulationPlayerState = {
  status: "idle",
  currentSecond: 0,
  durationSeconds: 0,
  speed: 1,
  seed: null,
  selectedEventId: null,
  showCommentary: true,
  showNames: true,
  showTacticalZones: false,
  showTrails: false,
};

export const useSimulationPlayerStore = create<SimulationPlayerStore>(
  (set) => ({
    ...initialSimulationPlayerState,
    loadTimeline: (durationSeconds, seed) =>
      set({
        status: "idle",
        currentSecond: 0,
        durationSeconds: Math.max(0, durationSeconds),
        seed,
        selectedEventId: null,
      }),
    play: () =>
      set((state) => ({
        status:
          state.durationSeconds > 0 &&
          state.currentSecond < state.durationSeconds
            ? "playing"
            : state.status,
      })),
    pause: () =>
      set((state) => ({
        status: state.status === "playing" ? "paused" : state.status,
      })),
    seek: (second) =>
      set((state) => {
        const currentSecond = Math.min(
          state.durationSeconds,
          Math.max(0, second),
        );
        return {
          currentSecond,
          status:
            state.durationSeconds > 0 && currentSecond === state.durationSeconds
              ? "ended"
              : state.status === "ended"
                ? "paused"
                : state.status,
        };
      }),
    setSpeed: (speed) => {
      if (PLAYBACK_SPEEDS.includes(speed)) {
        set({ speed });
      }
    },
    selectEvent: (selectedEventId) => set({ selectedEventId }),
    toggleCommentary: () =>
      set((state) => ({ showCommentary: !state.showCommentary })),
    toggleNames: () => set((state) => ({ showNames: !state.showNames })),
    toggleTacticalZones: () =>
      set((state) => ({ showTacticalZones: !state.showTacticalZones })),
    toggleTrails: () => set((state) => ({ showTrails: !state.showTrails })),
    restartSameSeed: () =>
      set({ status: "idle", currentSecond: 0, selectedEventId: null }),
    reset: () => set(initialSimulationPlayerState),
  }),
);
