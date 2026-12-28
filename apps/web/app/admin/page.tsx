import { Badge } from "@world-cup/ui/components/badge";
import type { Metadata } from "next";

import { ProviderHealth } from "@/features/admin/provider-health";

export const metadata: Metadata = {
  title: "Administration",
};

export default function AdminPage() {
  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <Badge variant="secondary">Administrator</Badge>
        <h1 className="text-3xl font-bold tracking-tight">Administration</h1>
        <p className="max-w-2xl text-muted-foreground">
          Inspect configured provider state, the last successful raw snapshot,
          record coverage, and operator-visible failures.
        </p>
      </section>
      <ProviderHealth />
    </div>
  );
}
