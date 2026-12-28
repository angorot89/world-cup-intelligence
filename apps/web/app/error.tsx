"use client";

import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@world-cup/ui/components/alert";
import { Button } from "@world-cup/ui/components/button";

export default function ErrorPage({
  reset,
}: {
  error: Error;
  reset: () => void;
}) {
  return (
    <div className="mx-auto max-w-xl py-12">
      <Alert variant="destructive">
        <AlertTitle>This page could not be loaded</AlertTitle>
        <AlertDescription>
          The failure has not changed any published prediction or source data.
        </AlertDescription>
      </Alert>
      <Button className="mt-6" onClick={reset}>
        Try again
      </Button>
    </div>
  );
}
