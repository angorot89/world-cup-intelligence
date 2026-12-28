import {
  sessionResponseSchema,
  sessionUserSchema,
} from "@world-cup/shared-types";
import type { SessionUser } from "@world-cup/shared-types";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { backendUrl } from "@/lib/server/backend";

const ACCESS_COOKIE_NAME = "wc_access";

export async function getSessionUser(): Promise<SessionUser | null> {
  const cookieStore = await cookies();

  if (!cookieStore.has(ACCESS_COOKIE_NAME)) {
    return null;
  }

  try {
    const response = await fetch(backendUrl("/api/v1/auth/me"), {
      cache: "no-store",
      headers: {
        accept: "application/json",
        cookie: cookieStore.toString(),
      },
      signal: AbortSignal.timeout(3_000),
    });

    if (!response.ok) {
      return null;
    }

    const payload: unknown = await response.json();
    const wrappedSession = sessionResponseSchema.safeParse(payload);
    if (wrappedSession.success) {
      return wrappedSession.data.user;
    }

    const directUser = sessionUserSchema.safeParse(payload);
    return directUser.success ? directUser.data : null;
  } catch {
    return null;
  }
}

export async function requireAdmin(): Promise<SessionUser> {
  const user = await getSessionUser();

  if (user === null) {
    redirect("/login?next=/admin");
  }

  if (!user.isActive || !user.roles.includes("admin")) {
    redirect("/forbidden");
  }

  return user;
}
