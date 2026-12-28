import { NextResponse } from "next/server";

import { loginSchema } from "@/features/auth/login-schema";
import { backendUnavailableResponse, backendUrl } from "@/lib/server/backend";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  let payload: unknown;

  try {
    payload = await request.json();
  } catch {
    return NextResponse.json(
      {
        error: {
          code: "invalid_json",
          message: "The request body must be valid JSON.",
        },
      },
      { status: 400 },
    );
  }

  const parsed = loginSchema.safeParse(payload);
  if (!parsed.success) {
    return NextResponse.json(
      {
        error: {
          code: "validation_error",
          message: "Check the highlighted fields and try again.",
          fieldErrors: parsed.error.flatten().fieldErrors,
        },
      },
      { status: 422 },
    );
  }

  try {
    const backendResponse = await fetch(backendUrl("/api/v1/auth/login"), {
      method: "POST",
      cache: "no-store",
      headers: {
        accept: "application/json",
        "content-type": "application/json",
      },
      body: JSON.stringify(parsed.data),
      redirect: "manual",
      signal: AbortSignal.timeout(5_000),
    });

    const responseBody = await backendResponse.text();
    const response = new NextResponse(responseBody || null, {
      status: backendResponse.status,
      headers: {
        "cache-control": "no-store",
        "content-type":
          backendResponse.headers.get("content-type") ?? "application/json",
      },
    });

    for (const setCookie of backendResponse.headers.getSetCookie()) {
      response.headers.append("set-cookie", setCookie);
    }

    return response;
  } catch {
    return backendUnavailableResponse();
  }
}
