import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import { AlertCircle, ShieldCheck } from "lucide-react";

import type { ProductSource } from "@/lib/api/client";
import { formatKickoff, formatPercent, humanize } from "@/lib/format";

function gapLabel(gap: Record<string, unknown>): string {
  for (const key of ["category", "feature", "name", "type"]) {
    if (typeof gap[key] === "string") return humanize(gap[key]);
  }
  return "Unspecified coverage gap";
}

function gapDetail(gap: Record<string, unknown>): string {
  for (const key of ["reason", "detail", "message"]) {
    if (typeof gap[key] === "string") return gap[key];
  }
  return JSON.stringify(gap);
}

export function SourceCoverage({
  sources,
  gaps,
}: {
  sources: ProductSource[];
  gaps: Record<string, unknown>[];
}) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <ShieldCheck aria-hidden="true" className="size-5 text-success" />
          <CardTitle className="text-base">Source attribution</CardTitle>
          <CardDescription>
            Observation and raw-content fingerprints make facts auditable.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {sources.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No source observations are attached.
            </p>
          ) : (
            <ul className="space-y-4">
              {sources.map((source) => (
                <li key={source.observationId} className="text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">{source.providerName}</span>
                    <Badge variant="outline">{source.sourceName}</Badge>
                    <Badge variant="secondary">
                      {humanize(source.factType)}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    First observed {formatKickoff(source.firstObservedAt)} ·
                    fetched {formatKickoff(source.fetchedAt)}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Observation confidence {formatPercent(source.confidence, 0)}
                    {source.attribution ? ` · ${source.attribution}` : ""}
                  </p>
                  <code className="mt-1 block overflow-hidden text-ellipsis text-[0.68rem] text-muted-foreground">
                    sha256:{source.rawSha256}
                  </code>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card className={gaps.length ? "border-warning/50" : undefined}>
        <CardHeader>
          <AlertCircle
            aria-hidden="true"
            className={
              gaps.length ? "size-5 text-warning" : "size-5 text-success"
            }
          />
          <CardTitle className="text-base">Coverage gaps</CardTitle>
          <CardDescription>
            Unavailable inputs reduce confidence; they are never filled
            silently.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {gaps.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No declared coverage gaps.
            </p>
          ) : (
            <ul className="space-y-3">
              {gaps.map((gap, index) => (
                <li
                  key={`${gapLabel(gap)}-${index}`}
                  className="rounded-lg bg-warning/10 p-3 text-sm"
                >
                  <p className="font-semibold">{gapLabel(gap)}</p>
                  <p className="mt-1 break-words text-muted-foreground">
                    {gapDetail(gap)}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
