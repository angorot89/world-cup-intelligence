import { expect, test } from "@playwright/test";

import {
  backtestCandidate,
  evaluation,
  lockedBacktest,
  matchDetail,
  matchSources,
  matchSummary,
  prediction,
  simulation,
  tournamentBracket,
  tournamentSimulation,
} from "./fixtures/product";

test("match center filters contract-backed fixtures", async ({ page }) => {
  await page.route("**/api/v1/matches?*", async (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        items: [matchSummary],
        total: 1,
        page: 1,
        pageSize: 24,
      }),
    }),
  );
  await page.goto("/matches");

  await expect(
    page.getByRole("heading", { name: "Match center" }),
  ).toBeVisible();
  await expect(page.getByText("Test Alpha").first()).toBeVisible();
  await expect(page.getByLabel("Final score 2 to 1")).toBeVisible();
  await page.getByPlaceholder("Search teams, venue, or city").fill("Alpha");
  await expect(page.getByText("1 verified match")).toBeVisible();
});

test("match intelligence labels model output and provenance", async ({
  page,
}) => {
  await page.route(`**/api/v1/matches/${matchSummary.id}`, async (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(matchDetail),
    }),
  );
  await page.route(
    `**/api/v1/matches/${matchSummary.id}/prediction`,
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(prediction),
      }),
  );
  await page.route(
    `**/api/v1/matches/${matchSummary.id}/sources`,
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(matchSources),
      }),
  );
  await page.goto(`/matches/${matchSummary.id}`);

  await expect(page.getByRole("heading", { name: "Test Alpha" })).toBeVisible();
  await expect(page.getByLabel("Final score 2 to 1")).toBeVisible();
  await expect(
    page.getByText("90-minute score unavailable from provider"),
  ).toBeVisible();
  await expect(page.getByText("After extra time 2–1")).toBeVisible();
  await expect(page.getByText("90 minutes 2–1")).toHaveCount(0);
  await expect(page.getByText("Published outcome probabilities")).toBeVisible();
  await expect(page.getByText("Immutable publication record")).toBeVisible();
  await expect(page.getByText("Test provider fixture")).toBeVisible();
});

test("blind backtest keeps the result out of view until reveal", async ({
  page,
  context,
  baseURL,
}) => {
  await context.addCookies([
    { name: "wc_access", value: "test-only-session", url: baseURL! },
  ]);
  await page.route("**/api/v1/backtests?page=1&pageSize=50", async (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        items: [lockedBacktest],
        total: 1,
        page: 1,
        pageSize: 50,
      }),
    }),
  );
  await page.route(
    "**/api/v1/backtests/matches?page=1&pageSize=100",
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [backtestCandidate],
          total: 1,
          page: 1,
          pageSize: 100,
        }),
      }),
  );
  await page.route(
    `**/api/v1/backtests/${lockedBacktest.id}/reveal`,
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(evaluation),
      }),
  );
  await page.goto("/backtests");

  await expect(page.getByText("Actual result is hidden")).toBeVisible();
  await expect(page.getByText("Observed result", { exact: true })).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "Reveal result and score" }).click();
  await expect(
    page.getByText("Observed result", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Actual: Win A")).toBeVisible();
});

test("historical lab creates a reconstructed result-free backtest", async ({
  page,
  context,
  baseURL,
}) => {
  await context.addCookies([
    { name: "wc_access", value: "test-only-session", url: baseURL! },
  ]);
  let listRequests = 0;
  let submittedBody: unknown;
  await page.route("**/api/v1/backtests?page=1&pageSize=50", async (route) => {
    listRequests += 1;
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        items: [lockedBacktest],
        total: 1,
        page: 1,
        pageSize: 50,
      }),
    });
  });
  await page.route(
    "**/api/v1/backtests/matches?page=1&pageSize=100",
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [backtestCandidate],
          total: 1,
          page: 1,
          pageSize: 100,
        }),
      }),
  );
  await page.route("**/api/v1/backtests", async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    submittedBody = route.request().postDataJSON();
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    await route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify(lockedBacktest),
    });
  });

  await page.goto("/backtests");
  await page.getByRole("button", { name: "Lock blind backtest" }).click();

  await expect(page.getByRole("status")).toContainText(
    "Blind run locked successfully",
  );
  await expect.poll(() => listRequests).toBeGreaterThanOrEqual(2);
  expect(submittedBody).toEqual({
    matchId: matchSummary.id,
    knowledgeMode: "reconstructed",
    seed: 2026,
  });
  expect(submittedBody).not.toHaveProperty("predictionId");
});

test("tournament view exposes reproducible advancement probabilities", async ({
  page,
}) => {
  await page.route("**/api/v1/tournaments/current", async (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        id: matchSummary.tournamentId,
        name: "Test Cup",
        edition: "2026 test edition",
        status: "active",
        startAt: "2026-06-01T00:00:00Z",
        endAt: "2026-07-15T00:00:00Z",
      }),
    }),
  );
  await page.route(
    `**/api/v1/tournaments/${matchSummary.tournamentId}/probabilities`,
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(tournamentSimulation),
      }),
  );
  await page.route(
    `**/api/v1/tournaments/${matchSummary.tournamentId}/bracket`,
    async (route) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(tournamentBracket),
      }),
  );
  await page.goto("/tournament");

  await expect(page.getByText("Test Cup")).toBeVisible();
  await expect(page.getByText("Completed-result lock policy")).toBeVisible();
  await expect(page.getByText("Official bracket mapping")).toBeVisible();
  await expect(page.getByText("Projected advancement ladder")).toBeVisible();
});

test("watch player is driven by the structured event feed", async ({
  page,
}) => {
  await page.route("**/api/v1/simulations/test-simulation-1", async (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(simulation),
    }),
  );
  await page.route(`**/api/v1/matches/${matchSummary.id}`, async (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(matchDetail),
    }),
  );
  await page.goto("/watch/test-simulation-1");

  await expect(page.getByText("Completed replay")).toBeVisible();
  await expect(page.getByRole("button", { name: "Play replay" })).toBeVisible();
  await expect(page.getByText("Goal scored")).toBeVisible();
  await expect(
    page.getByText(/no player positions are invented/i),
  ).toBeVisible();
  await page.getByRole("button", { name: "Play replay" }).click();
  await expect(
    page.getByRole("button", { name: "Pause replay" }),
  ).toBeVisible();
});
