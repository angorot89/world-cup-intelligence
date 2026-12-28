import type { Metadata } from "next";

import { SimulationPlayer } from "@/features/watch/simulation-player";

export const metadata: Metadata = { title: "Watch simulation" };

export default async function WatchPage({
  params,
}: {
  params: Promise<{ simulationId: string }>;
}) {
  const { simulationId } = await params;
  return <SimulationPlayer simulationId={simulationId} />;
}
