import { Badge } from "@world-cup/ui/components/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@world-cup/ui/components/card";
import type { Metadata, Route } from "next";

import { LoginForm } from "@/features/auth/login-form";

export const metadata: Metadata = {
  title: "Administrator sign in",
};

interface LoginPageProps {
  searchParams: Promise<{ next?: string | string[] }>;
}

function safeRedirect(value: string | string[] | undefined): Route {
  if (
    typeof value === "string" &&
    value.startsWith("/") &&
    !value.startsWith("//")
  ) {
    return value as Route;
  }

  return "/admin";
}

export default async function LoginPage({ searchParams }: LoginPageProps) {
  const { next } = await searchParams;

  return (
    <div className="mx-auto max-w-md py-8 sm:py-14">
      <Card>
        <CardHeader>
          <Badge variant="secondary" className="mb-3 w-fit">
            Restricted access
          </Badge>
          <CardTitle>Administrator sign in</CardTitle>
          <CardDescription>
            Provider settings, model publication, and audit controls require an
            authorized administrator account.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <LoginForm redirectTo={safeRedirect(next)} />
        </CardContent>
      </Card>
    </div>
  );
}
