import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

export function GET(): NextResponse {
  return NextResponse.json(
    {
      status: "ok",
      service: "web",
      checkedAt: new Date().toISOString(),
    },
    {
      headers: { "cache-control": "no-store" },
    },
  );
}
