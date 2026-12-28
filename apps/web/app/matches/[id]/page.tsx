import type { Metadata } from "next";

import { MatchDetailView } from "@/features/matches/match-detail-view";

export const metadata: Metadata = { title: "Match intelligence" };

export default async function MatchDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <MatchDetailView matchId={id} />;
}
