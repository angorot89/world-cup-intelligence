import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { Database, LockKeyhole, ShieldCheck } from "lucide-react";

import { SystemHealthCard } from "@/components/system-health-card";
import { DashboardOverview } from "@/features/dashboard/dashboard-overview";

const principles = [
  {
    title: "Verified data only",
    description:
      "Runtime football facts will appear only after a source and observation timestamp have been recorded.",
    icon: Database,
  },
  {
    title: "Temporal integrity",
    description:
      "Historical predictions will be built from information available before the selected kickoff cutoff.",
    icon: LockKeyhole,
  },
  {
    title: "Reproducible estimates",
    description:
      "Published predictions and simulations will retain their model version, data snapshot, and random seed.",
    icon: ShieldCheck,
  },
];

export default function DashboardPage() {
  return (
    <div className="space-y-8">
      <section className="max-w-3xl space-y-4">
        <Badge variant="outline">Live intelligence workspace</Badge>
        <div className="space-y-3">
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">
            World Cup 2026 Intelligence
          </h1>
          <p className="text-base leading-relaxed text-muted-foreground sm:text-lg">
            A provenance-first platform for calibrated match predictions, blind
            historical evaluation, tournament simulation, and watchable 2D match
            scenarios.
          </p>
        </div>
      </section>

      <DashboardOverview />

      <section className="grid gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(18rem,1fr)]">
        <div className="rounded-xl border bg-[linear-gradient(135deg,var(--color-primary),color-mix(in_oklab,var(--color-primary),black_26%))] p-6 text-primary-foreground">
          <p className="text-sm font-semibold opacity-80">
            Four connected modes
          </p>
          <h2 className="mt-2 text-2xl font-bold">
            Predict, audit, simulate, then watch.
          </h2>
          <p className="mt-3 max-w-2xl text-sm leading-relaxed opacity-85">
            Every displayed estimate links back to a cutoff-safe snapshot, model
            version, and deterministic seed. Missing coverage stays visible
            instead of being guessed.
          </p>
        </div>
        <SystemHealthCard />
      </section>

      <section aria-labelledby="integrity-heading" className="space-y-4">
        <div>
          <h2 id="integrity-heading" className="text-xl font-semibold">
            Built around data integrity
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            These controls are architectural requirements, not optional labels.
          </p>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          {principles.map((principle) => {
            const Icon = principle.icon;
            return (
              <Card key={principle.title}>
                <CardHeader>
                  <Icon aria-hidden="true" className="size-5 text-primary" />
                  <CardTitle className="pt-2 text-base">
                    {principle.title}
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <CardDescription>{principle.description}</CardDescription>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </section>
    </div>
  );
}
