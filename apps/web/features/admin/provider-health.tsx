"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { Activity, ExternalLink, ShieldAlert } from "lucide-react";

import {
  DataError,
  LoadingCards,
  NoData,
} from "@/components/product/data-state";
import { footballApi } from "@/lib/api/client";
import { formatKickoff, humanize } from "@/lib/format";

function healthVariant(
  status: string | null,
): "success" | "warning" | "destructive" | "outline" {
  if (status === "healthy" || status === "ok") return "success";
  if (status === "degraded") return "warning";
  if (status === "unavailable" || status === "failed") return "destructive";
  return "outline";
}

export function ProviderHealth() {
  const query = useQuery({
    queryKey: ["provider-health"],
    queryFn: footballApi.providers,
  });
  if (query.isPending) return <LoadingCards count={3} />;
  if (query.isError) {
    return (
      <DataError
        error={query.error}
        retry={() => void query.refetch()}
        title="Provider health unavailable"
      />
    );
  }
  if (query.data.length === 0) {
    return (
      <NoData
        title="No providers are configured"
        description="No source is enabled and no external data has been collected. Provider records appear only after terms, licensing, and adapter configuration have been reviewed."
      />
    );
  }
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {query.data.map((provider) => {
        const health = provider.latestHealthStatus;
        const capabilities = Object.keys(provider.capabilities);
        return (
          <Card
            key={provider.id}
            className={!provider.enabled ? "opacity-75" : undefined}
          >
            <CardHeader>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <CardTitle className="text-base">
                    {provider.displayName}
                  </CardTitle>
                  <CardDescription className="mt-1">
                    {provider.kind} · {provider.key}
                  </CardDescription>
                </div>
                <Badge variant={healthVariant(health)}>
                  {health ? humanize(health) : "Never checked"}
                </Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex items-center gap-2 text-sm">
                {provider.enabled ? (
                  <Activity
                    aria-hidden="true"
                    className="size-4 text-success"
                  />
                ) : (
                  <ShieldAlert
                    aria-hidden="true"
                    className="size-4 text-muted-foreground"
                  />
                )}
                <span>
                  {provider.enabled
                    ? "Ingestion enabled"
                    : "Administratively disabled"}
                </span>
              </div>
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2 text-xs">
                <dt className="text-muted-foreground">Last health check</dt>
                <dd className="text-right">
                  {provider.latestHealthCheckedAt
                    ? formatKickoff(provider.latestHealthCheckedAt)
                    : "Never"}
                </dd>
                <dt className="text-muted-foreground">Environment</dt>
                <dd className="text-right">
                  {humanize(provider.environmentScope)}
                </dd>
                <dt className="text-muted-foreground">Priority</dt>
                <dd className="text-right tabular-nums">{provider.priority}</dd>
                <dt className="text-muted-foreground">Adapter</dt>
                <dd className="text-right">{provider.adapterVersion}</dd>
              </dl>
              <div>
                {provider.licenseUrl ? (
                  <a
                    href={provider.licenseUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                  >
                    {provider.licenseName}
                    <ExternalLink aria-hidden="true" className="size-3" />
                  </a>
                ) : (
                  <p className="text-xs font-semibold">
                    {provider.licenseName}
                  </p>
                )}
                {provider.attribution ? (
                  <p className="mt-1 text-xs text-muted-foreground">
                    {provider.attribution}
                  </p>
                ) : null}
              </div>
              {capabilities.length ? (
                <div className="flex flex-wrap gap-1">
                  {capabilities.map((capability) => (
                    <Badge key={capability} variant="outline">
                      {humanize(capability)}
                    </Badge>
                  ))}
                </div>
              ) : null}
              {provider.adminDisabledReason ? (
                <p className="rounded-md bg-warning/10 p-2 text-xs text-warning-foreground">
                  {provider.adminDisabledReason}
                </p>
              ) : null}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
