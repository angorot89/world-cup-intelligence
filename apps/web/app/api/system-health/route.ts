import type { ServiceHealth, SystemHealth } from "@world-cup/shared-types";
import { NextResponse } from "next/server";

import { backendUrl } from "@/lib/server/backend";

export const dynamic = "force-dynamic";

function backendReportsReady(payload: unknown): boolean {
  if (
    typeof payload !== "object" ||
    payload === null ||
    !("status" in payload)
  ) {
    return false;
  }

  const status = (payload as { status: unknown }).status;
  return status === "ok" || status === "healthy" || status === "ready";
}

export async function GET(): Promise<NextResponse<SystemHealth>> {
  const checkedAt = new Date().toISOString();
  const web: ServiceHealth = {
    service: "web",
    status: "ok",
    checkedAt,
  };

  let api: ServiceHealth;

  try {
    const response = await fetch(backendUrl("/health/ready"), {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(2_500),
    });
    const payload: unknown = await response.json();

    api = {
      service: "api",
      status: response.ok && backendReportsReady(payload) ? "ok" : "degraded",
      checkedAt,
    };
  } catch {
    api = {
      service: "api",
      status: "unavailable",
      checkedAt,
    };
  }

  const status = api.status === "ok" ? "ok" : "degraded";
  return NextResponse.json(
    {
      status,
      checkedAt,
      services: [web, api],
    },
    {
      headers: { "cache-control": "no-store" },
    },
  );
}
