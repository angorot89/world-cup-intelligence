import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@world-cup/ui/components/alert";
import { Button } from "@world-cup/ui/components/button";
import { Card, CardContent } from "@world-cup/ui/components/card";
import { AlertTriangle, Database, RefreshCw } from "lucide-react";

import { ApiClientError } from "@/lib/api/client";

export function DataError({
  error,
  retry,
  title = "Data is temporarily unavailable",
}: {
  error: unknown;
  retry?: () => void;
  title?: string;
}) {
  const detail =
    error instanceof ApiClientError
      ? error.message
      : "The intelligence API could not be reached. No values have been substituted.";

  return (
    <Alert variant="warning" className="items-start">
      <AlertTriangle aria-hidden="true" className="size-4" />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>{detail}</p>
        {error instanceof ApiClientError && error.requestId ? (
          <p className="mt-1 text-xs">Request ID: {error.requestId}</p>
        ) : null}
        {retry ? (
          <Button className="mt-3" size="sm" variant="outline" onClick={retry}>
            <RefreshCw aria-hidden="true" className="size-4" />
            Try again
          </Button>
        ) : null}
      </AlertDescription>
    </Alert>
  );
}

export function NoData({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <Card className="border-dashed">
      <CardContent className="flex min-h-44 flex-col items-center justify-center px-6 py-10 text-center">
        <Database
          aria-hidden="true"
          className="mb-3 size-6 text-muted-foreground"
        />
        <h2 className="font-semibold">{title}</h2>
        <p className="mt-2 max-w-xl text-sm leading-relaxed text-muted-foreground">
          {description}
        </p>
      </CardContent>
    </Card>
  );
}

export function LoadingCards({ count = 3 }: { count?: number }) {
  return (
    <div
      aria-label="Loading data"
      className="grid gap-4 md:grid-cols-2 lg:grid-cols-3"
    >
      {Array.from({ length: count }, (_, index) => (
        <div
          key={index}
          className="h-40 animate-pulse rounded-xl border bg-muted/60"
        />
      ))}
    </div>
  );
}
