import { expect, test } from "@playwright/test";

test("dashboard renders an honest no-data state", async ({ page }) => {
  await page.goto("/");

  await expect(
    page.getByRole("heading", { name: "World Cup 2026 Intelligence" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "No official tournament data has been ingested",
    }),
  ).toBeVisible();
  await expect(
    page.getByText(/does not substitute demonstration teams/i),
  ).toBeVisible();
});

test("navigation adapts between desktop and mobile layouts", async ({
  page,
}, testInfo) => {
  await page.goto("/");

  if (testInfo.project.name === "mobile-chromium") {
    const menu = page.getByText("Menu", { exact: true });
    await expect(menu).toBeVisible();
    await menu.click();
    await expect(
      page.getByRole("navigation", { name: "Mobile navigation" }),
    ).toBeVisible();
  } else {
    await expect(
      page.getByRole("navigation", { name: "Primary navigation" }),
    ).toBeVisible();
  }
});

test("frontend liveness endpoint reports the web service", async ({
  request,
}) => {
  const response = await request.get("/healthz");
  expect(response.ok()).toBe(true);
  await expect(response.json()).resolves.toMatchObject({
    status: "ok",
    service: "web",
  });
});

test("login validates credentials in the browser", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email address").fill("invalid");
  await page.getByLabel("Password").fill("short");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByText("Enter a valid email address.")).toBeVisible();
  await expect(
    page.getByText("Password must contain at least 8 characters."),
  ).toBeVisible();
});

test("admin route redirects an unauthenticated visitor", async ({ page }) => {
  await page.goto("/admin");

  await expect(page).toHaveURL(/\/login\?next=%2Fadmin$/);
  await expect(
    page.getByRole("heading", { name: "Administrator sign in" }),
  ).toBeVisible();
});
