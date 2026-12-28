"use client";

import { useMutation } from "@tanstack/react-query";
import { Button } from "@world-cup/ui/components/button";
import { Input } from "@world-cup/ui/components/input";
import { Play, RotateCw } from "lucide-react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { DataError } from "@/components/product/data-state";
import { footballApi } from "@/lib/api/client";

export function SimulationLauncher({ matchId }: { matchId: string }) {
  const router = useRouter();
  const [mode, setMode] = useState<
    "natural" | "representative" | "upset" | "custom"
  >("representative");
  const [seed, setSeed] = useState(2026);
  const mutation = useMutation({
    mutationFn: () => footballApi.createMatchSimulation(matchId, mode, seed),
    onSuccess: (job) => router.push(`/watch/${job.jobId}` as Route),
  });

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto]">
        <label className="text-sm">
          <span className="mb-1 block font-medium">Scenario</span>
          <select
            value={mode}
            onChange={(event) => setMode(event.target.value as typeof mode)}
            className="h-10 w-full rounded-md border border-input bg-background px-3 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <option value="representative">Representative</option>
            <option value="natural">Natural draw</option>
            <option value="upset">Upset scenario</option>
            <option value="custom">Custom</option>
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block font-medium">Deterministic seed</span>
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
          disabled={mutation.isPending || !Number.isInteger(seed) || seed < 0}
          onClick={() => mutation.mutate()}
        >
          {mutation.isPending ? (
            <RotateCw aria-hidden="true" className="size-4 animate-spin" />
          ) : (
            <Play aria-hidden="true" className="size-4" />
          )}
          Generate replay
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        The same model snapshot, scenario, and seed reproduce the same
        structured event timeline.
      </p>
      {mutation.isError ? <DataError error={mutation.error} /> : null}
    </div>
  );
}
