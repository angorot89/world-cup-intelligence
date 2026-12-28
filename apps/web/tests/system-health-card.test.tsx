import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { AppProviders } from "@/components/providers/app-providers";
import { SystemHealthCard } from "@/components/system-health-card";

beforeEach(() => {
  vi.unstubAllGlobals();
});

test("renders verified service health returned by the application route", async () => {
  const checkedAt = new Date().toISOString();
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          status: "ok",
          checkedAt,
          services: [
            { service: "web", status: "ok", checkedAt },
            { service: "api", status: "ok", checkedAt },
          ],
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    ),
  );

  render(
    <AppProviders>
      <SystemHealthCard />
    </AppProviders>,
  );

  expect(screen.getByLabelText("Loading system health")).toBeInTheDocument();
  expect(await screen.findByText("web")).toBeVisible();
  expect(screen.getByText("api")).toBeVisible();
  expect(screen.getAllByText("Operational")).toHaveLength(2);
});
