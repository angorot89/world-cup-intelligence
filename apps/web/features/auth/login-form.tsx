"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import {
  apiErrorEnvelopeSchema,
  apiProblemSchema,
} from "@world-cup/shared-types";
import { Alert, AlertDescription } from "@world-cup/ui/components/alert";
import { Button } from "@world-cup/ui/components/button";
import { Input } from "@world-cup/ui/components/input";
import { Label } from "@world-cup/ui/components/label";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { loginSchema } from "@/features/auth/login-schema";
import type { LoginInput } from "@/features/auth/login-schema";

async function errorMessage(response: Response): Promise<string> {
  try {
    const payload: unknown = await response.json();
    const parsed = apiErrorEnvelopeSchema.safeParse(payload);
    if (parsed.success) {
      return parsed.data.error.message;
    }

    const problem = apiProblemSchema.safeParse(payload);
    if (problem.success) {
      return problem.data.detail;
    }
  } catch {
    // The fallback below intentionally avoids exposing unexpected response text.
  }

  return "Sign-in failed. Check your credentials and try again.";
}

export function LoginForm({ redirectTo = "/admin" }: { redirectTo?: Route }) {
  const router = useRouter();
  const [submissionError, setSubmissionError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginInput>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  const onSubmit = handleSubmit(async (values) => {
    setSubmissionError(null);

    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          accept: "application/json",
          "content-type": "application/json",
        },
        body: JSON.stringify(values),
      });

      if (!response.ok) {
        setSubmissionError(await errorMessage(response));
        return;
      }

      router.replace(redirectTo);
      router.refresh();
    } catch {
      setSubmissionError(
        "The application service is unavailable. Try again shortly.",
      );
    }
  });

  return (
    <form className="space-y-5" noValidate onSubmit={onSubmit}>
      {submissionError !== null ? (
        <Alert variant="destructive">
          <AlertDescription>{submissionError}</AlertDescription>
        </Alert>
      ) : null}

      <div className="space-y-2">
        <Label htmlFor="email">Email address</Label>
        <Input
          id="email"
          type="email"
          autoComplete="username"
          inputMode="email"
          aria-invalid={errors.email !== undefined}
          aria-describedby={
            errors.email === undefined ? undefined : "email-error"
          }
          {...register("email")}
        />
        {errors.email !== undefined ? (
          <p id="email-error" className="text-sm text-destructive">
            {errors.email.message}
          </p>
        ) : null}
      </div>

      <div className="space-y-2">
        <Label htmlFor="password">Password</Label>
        <Input
          id="password"
          type="password"
          autoComplete="current-password"
          aria-invalid={errors.password !== undefined}
          aria-describedby={
            errors.password === undefined ? undefined : "password-error"
          }
          {...register("password")}
        />
        {errors.password !== undefined ? (
          <p id="password-error" className="text-sm text-destructive">
            {errors.password.message}
          </p>
        ) : null}
      </div>

      <Button className="w-full" type="submit" disabled={isSubmitting}>
        {isSubmitting ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
