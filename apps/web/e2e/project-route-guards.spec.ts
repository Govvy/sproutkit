import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * Project routes choose their guard through the `access` field on the
 * project seam entries (src/project/index.ts): "workspace" (default) keeps
 * RequireWorkspace, "user" needs a sign-in but no workspace, "public" needs
 * no session and renders outside the signed-in frame. The demo entries ship
 * with the template so each kind is provable here; every API call is mocked.
 */
const path = (page: Page) => expect.poll(() => new URL(page.url()).pathname);
const returnTo = (page: Page) => page.evaluate(() => window.localStorage.getItem("tf_return_to"));

const NO_WORKSPACES = { ...IDENTITY, workspaces: [], single_workspace: false };

const ANNOUNCEMENT = "You need a workspace to open that page. Showing your dashboard instead.";
const liveRegion = (page: Page) => page.locator('section[aria-live="polite"]');

const USER_HEADING = "Project Demo User Page";
const PUBLIC_HEADING = "Project Demo Public Page";

const signIn = async (page: Page) => {
  await page.getByLabel("Email").fill("e2e@example.com");
  await page.getByLabel("Password").fill("Passw0rd!23");
  await page.getByRole("button", { name: "Sign in" }).click();
};

test.describe("project route guards", () => {
  test("AC-1: a no-workspace user opens the user page in the signed-in frame, no announcement", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true, identity: NO_WORKSPACES });
    await page.goto("/project-demo-user");

    await path(page).toBe("/project-demo-user");
    await expect(page.getByRole("heading", { name: USER_HEADING })).toBeVisible();
    // Inside the signed-in frame: the sidebar carries the user entry.
    await expect(page.getByRole("link", { name: "Project Demo (user)" })).toBeVisible();
    await expect(page.locator("main").getByText("Active workspace: none")).toBeVisible();
    // No workspace-required announcement: sampled, not awaited, because sonner
    // auto-dismisses after 4s (same pattern as workspace-guard-redirect).
    const cards = liveRegion(page).locator("li");
    for (let i = 0; i < 5; i++) {
      expect(await cards.count()).toBe(0);
      await page.waitForTimeout(200);
    }
  });

  test("AC-2: a user with a workspace opens the user page", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/project-demo-user");

    await path(page).toBe("/project-demo-user");
    await expect(page.getByRole("heading", { name: USER_HEADING })).toBeVisible();
    await expect(page.locator("main").getByText("Active workspace: Acme Corp")).toBeVisible();
  });

  test("AC-3: a signed-out visitor is sent to sign in and lands back on the user page", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: false, identity: NO_WORKSPACES });
    await page.goto("/project-demo-user");

    await path(page).toBe("/login");
    expect(await returnTo(page)).toBe("/project-demo-user");

    await signIn(page);

    await page.waitForURL(/\/project-demo-user/);
    await expect(page.getByRole("heading", { name: USER_HEADING })).toBeVisible();
    expect(await returnTo(page)).toBeNull();
  });

  test("AC-4/AC-13: a signed-out visitor cold-loads the public page outside the signed-in frame", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: false });
    await page.goto("/project-demo-public");

    await path(page).toBe("/project-demo-public");
    await expect(page.getByRole("heading", { name: PUBLIC_HEADING })).toBeVisible();
    // No signed-in frame: no sidebar entry anywhere on the page.
    await expect(page.getByRole("link", { name: "Project Demo (public)" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Project Demo (user)" })).toHaveCount(0);
    // Rendering a public page records no sign-in destination.
    expect(await returnTo(page)).toBeNull();
  });

  test("AC-5: a signed-in user opens the public page in place", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/project-demo-public");

    await path(page).toBe("/project-demo-public");
    await expect(page.getByRole("heading", { name: PUBLIC_HEADING })).toBeVisible();
  });

  test("AC-6: a user with a workspace opens the default demo page unchanged", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/project-demo");

    await path(page).toBe("/project-demo");
    await expect(page.getByText("Example widget")).toBeVisible();
  });

  test("AC-7: a no-workspace user opening the default demo page is redirected with one announcement", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true, identity: NO_WORKSPACES });
    await page.goto("/project-demo");

    await path(page).toBe("/");
    await expect(page.getByText("Example widget")).toHaveCount(0);
    const region = liveRegion(page);
    await expect
      .poll(async () => ({
        cards: await region.locator("li").count(),
        text: (await region.textContent()) ?? "",
      }))
      .toEqual({ cards: 1, text: expect.stringContaining(ANNOUNCEMENT) });
  });

  test("AC-8: the default workspace-bucket entry never renders signed out", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await page.goto("/project-demo");

    await path(page).toBe("/login");
    expect(await returnTo(page)).toBe("/project-demo");
    await expect(page.getByText("Example widget")).toHaveCount(0);
  });

  test("AC-11: a no-workspace user reaches the user page from the menu", async ({ page }) => {
    await mockApi(page, { signedIn: true, identity: NO_WORKSPACES });
    await page.goto("/");

    await page.getByRole("link", { name: "Project Demo (user)" }).click();

    await path(page).toBe("/project-demo-user");
    await expect(page.getByRole("heading", { name: USER_HEADING })).toBeVisible();
  });

  test("AC-12: a workspace user lacking the named permission does not see the user item", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true, identity: { ...IDENTITY, permissions: [] } });
    await page.goto("/");

    await expect(page.getByRole("link", { name: "Project Demo (user)" })).toHaveCount(0);
    // The permission-less public item (naming none) still shows.
    await expect(page.getByRole("link", { name: "Project Demo (public)" })).toBeVisible();
  });

  test("AC-12: a workspace user holding the named permission sees the user item", async ({ page }) => {
    await mockApi(page, { signedIn: true, identity: { ...IDENTITY, permissions: ["member:read"] } });
    await page.goto("/");

    await expect(page.getByRole("link", { name: "Project Demo (user)" })).toBeVisible();
  });

  test("AC-13: a no-workspace user sees the public item and opens its page from the menu", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true, identity: NO_WORKSPACES });
    await page.goto("/");

    await page.getByRole("link", { name: "Project Demo (public)" }).click();

    await path(page).toBe("/project-demo-public");
    await expect(page.getByRole("heading", { name: PUBLIC_HEADING })).toBeVisible();
    // The public page renders outside the signed-in frame.
    await expect(page.getByRole("link", { name: "Project Demo (public)" })).toHaveCount(0);
  });
});
