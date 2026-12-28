"use client";

import { useQuery } from "@tanstack/react-query";
import { systemHealthSchema } from "@world-cup/shared-types";
import type {
  ServiceHealth,
  ServiceHealthStatus,
  SystemHealth,
} from "@world-cup/shared-types";
import { Alert, AlertDescription } from "@world-cup/ui/components/alert";
import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { Skeleton } from "@world-cup/ui/components/skeleton";

async function fetchSystemHealth(): Promise<SystemHealth> {
  const response = await fetch("/api/system-health", {
    cache: "no-store",
    headers: { accept: "application/json" },
  });

  if (!response.ok) {
    throw new Error("Health status could not be loaded.");
  }

  const payload: unknown = await response.json();
  return systemHealthSchema.parse(payload);
}

function badgeVariant(status: ServiceHealthStatus) {
  if (status === "ok") {
    return "success" as const;
  }

  if (status === "degraded") {
    return "warning" as const;
  }

  return "destructive" as const;
}

function statusLabel(status: ServiceHealthStatus): string {
  if (status === "ok") {
    return "Operational";
  }

  if (status === "degraded") {
    return "Degraded";
  }

  return "Unavailable";
}

function ServiceRow({ service }: { service: ServiceHealth }) {
  return (
    <li className="flex items-center justify-between gap-4 py-2">
      <span className="text-sm font-medium capitalize">{service.service}</span>
      <Badge variant={badgeVariant(service.status)}>
        {statusLabel(service.status)}
      </Badge>
    </li>
  );
}

export function SystemHealthCard() {
  const healthQuery = useQuery({
    queryKey: ["system-health"],
    queryFn: fetchSystemHealth,
    refetchInterval: 30_000,
  });

  return (
    <Card aria-live="polite">
      <CardHeader>
        <CardTitle>System health</CardTitle>
        <CardDescription>
          Live availability of the frontend and application API.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {healthQuery.isPending ? (
          <div aria-label="Loading system health" className="space-y-3">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : healthQuery.isError ? (
          <Alert variant="destructive">
            <AlertDescription>
              System health could not be verified. Try again shortly.
            </AlertDescription>
          </Alert>
        ) : (
          <>
            <ul className="divide-y divide-border">
              {healthQuery.data.services.map((service) => (
                <ServiceRow key={service.service} service={service} />
              ))}
            </ul>
            <p className="mt-3 text-xs text-muted-foreground">
              Checked{" "}
              {new Date(healthQuery.data.checkedAt).toLocaleTimeString()}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
