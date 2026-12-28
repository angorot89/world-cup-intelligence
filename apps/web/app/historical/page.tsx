import type { Metadata } from "next";

import { PageHeader } from "@/components/product/page-header";
import { MatchList } from "@/features/matches/match-list";

export const metadata: Metadata = { title: "Historical laboratory" };

export default function HistoricalPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Historical laboratory"
        title="Explore observed history"
        description="Search normalized historical internationals and inspect only facts retained with their source, observation time, and publication cutoff."
      />
      <MatchList scope="historical" />
    </div>
  );
}
