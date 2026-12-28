import type { Metadata } from "next";

import { PageHeader } from "@/components/product/page-header";
import { MatchList } from "@/features/matches/match-list";

export const metadata: Metadata = { title: "Match center" };

export default function MatchesPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Current tournament"
        title="Match center"
        description="Browse source-backed fixtures and open immutable published predictions. Times are shown in your local timezone."
      />
      <MatchList />
    </div>
  );
}
