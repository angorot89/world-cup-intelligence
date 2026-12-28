import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import DashboardPage from "@/app/page";
import { AppProviders } from "@/components/providers/app-providers";

test("states honestly that no official data is available", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        new Response(
          JSON.stringify({ items: [], total: 0, page: 1, pageSize: 6 }),
          { status: 200, headers: { "content-type": "application/json" } },
        ),
      ),
  );

  render(
    <AppProviders>
      <DashboardPage />
    </AppProviders>,
  );

  expect(
    await screen.findByRole("heading", {
      name: "No official tournament data has been ingested",
    }),
  ).toBeVisible();
  expect(
    screen.getByText(/does not substitute demonstration teams/i),
  ).toBeVisible();
});
