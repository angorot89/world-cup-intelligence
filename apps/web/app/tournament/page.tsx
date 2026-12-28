import type { Metadata } from "next";

import { PageHeader } from "@/components/product/page-header";
import { TournamentLab } from "@/features/tournament/tournament-lab";

export const metadata: Metadata = { title: "Tournament simulator" };

export default function TournamentPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="48-team Monte Carlo"
        title="Tournament simulator"
        description="Propagate calibrated match uncertainty through official group rules and the data-driven knockout mapping, while locking every completed result."
      />
      <TournamentLab />
    </div>
  );
}
