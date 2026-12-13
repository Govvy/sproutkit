import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { ACCESS_TOKEN, mockApi } from "./mock-api";

/**
 * Session persistence across reload (#1919): the access token is in-memory
 * only, so every boot depends on one silent `POST /auth/refresh` with the
 * HttpOnly cookie. These specs count those POSTs through the mock API.
 *
 * Behavioral coverage lives here (Playwright), not in `node --test`:
 * `node --test` cannot load `dataProvider.ts` / `authProvider.ts`
 * (`import.meta.env` plus runtime axios / simple-rest imports) — PC2-01.
 * Every backend call is mocked, so no backend is needed.
 */
const path = (page: Page) => expect.poll(() => new URL(page.url()).pathname);

function countRefreshes(page: Page) {
  const counter = { count: 0 };
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.endsWith("/auth/refresh")) counter.count += 1;
  });
  return counter;
}

const signedInUser = (page: Page) => page.getByRole("button", { name: /e2e@example\.com/ });

test.describe("session persistence across reload", () => {
  test("AC-1: a still-valid session stays authenticated on the same page after reload", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/api-keys?page=2");

    await expect(signedInUser(page)).toBeVisible();
    expect(new URL(page.url()).pathname).toBe("/api-keys");
    expect(new URL(page.url()).search).toBe("?page=2");
  });

  test("AC-2: boot with no in-memory token but a live cookie sends exactly one refresh", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: true });
    await page.goto("/");

    await expect(signedInUser(page)).toBeVisible();
    // Let any duplicate boot refresh land before judging the count.
    await page.waitForTimeout(1_000);
    expect(refreshes.count).toBe(1);
  });

  test("AC-4: cleared local storage with a valid cookie still restores the session", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: true });
    // Simulate cleared/evicted local storage: the signed-in marker is gone
    // on every load. Registered after mockApi, so it runs after any seeding.
    await page.addInitScript(() => window.localStorage.removeItem("tf_has_session"));
    await page.goto("/api-keys?page=2");

    await expect(signedInUser(page)).toBeVisible();
    expect(new URL(page.url()).pathname).toBe("/api-keys");
    await page.waitForTimeout(1_000);
    expect(refreshes.count).toBe(1);
  });

  test("AC-4: boot with no live cookie sends exactly one refresh and shows sign-in", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: false });
    await page.goto("/api-keys");

    await path(page).toBe("/login");
    await expect(page.getByLabel("Email")).toBeVisible();
    await page.waitForTimeout(1_000);
    expect(refreshes.count).toBe(1);
  });

  test("AC-6: a server-rejected cookie redirects to sign-in once, with no repeat in that boot", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: true });
    // Registered after mockApi, so the rejection wins over its generic stub.
    await page.route("**/api/v1/auth/refresh", (route) =>
      route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({ detail: "session revoked" }),
      }),
    );
    await page.goto("/api-keys?page=2");

    await path(page).toBe("/login");
    expect(await page.evaluate(() => window.localStorage.getItem("tf_return_to"))).toBe(
      "/api-keys?page=2",
    );
    await page.waitForTimeout(1_000);
    expect(refreshes.count).toBe(1);
  });

  test("AC-5: concurrent boot callers against a slow refresh send exactly one POST", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: true });
    // Registered after mockApi: hold the refresh open so boot-time callers
    // pile up on the single-flight exchange instead of racing past it.
    await page.route("**/api/v1/auth/refresh", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 800));
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
      });
    });
    await page.goto("/api-keys?page=2");

    await expect(signedInUser(page)).toBeVisible();
    await page.waitForTimeout(1_000);
    expect(refreshes.count).toBe(1);
  });

  test("AC-7: a failed logout revocation stays signed in (no clear, no redirect)", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true });
    // Registered after mockApi, so the failure wins over its generic 204.
    await page.route("**/api/v1/auth/logout", (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "boom" }),
      }),
    );
    await page.goto("/");
    await expect(signedInUser(page)).toBeVisible();

    await signedInUser(page).click();
    await page.getByRole("menuitem", { name: "Logout" }).click();

    // Give a fire-and-forget logout time to (wrongly) redirect, then judge:
    // the pinned observable is success:false with local state retained.
    await page.waitForTimeout(1_500);
    expect(new URL(page.url()).pathname).toBe("/");
    expect(await page.evaluate(() => window.localStorage.getItem("tf_identity"))).not.toBeNull();
    await expect(signedInUser(page)).toBeVisible();
  });

  test("AC-7: after a completed sign-out, a reload does not restore the session", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: true });
    await page.goto("/");
    await expect(signedInUser(page)).toBeVisible();

    await signedInUser(page).click();
    await page.getByRole("menuitem", { name: "Logout" }).click();
    await path(page).toBe("/login");
    await expect(page.getByLabel("Email")).toBeVisible();
    // Let the post-logout /login check settle before snapshotting, so its
    // refresh is not counted into the reload boot below.
    await page.waitForTimeout(1_000);

    const beforeReload = refreshes.count;
    await page.reload();
    await expect(page.getByLabel("Email")).toBeVisible();
    await page.waitForTimeout(1_000);
    expect(new URL(page.url()).pathname).toBe("/login");
    expect(refreshes.count - beforeReload).toBe(1);
  });

  test("AC-8: a stalled refresh still settles boot to sign-in within the timeout bound", async ({
    page,
  }) => {
    const refreshes = countRefreshes(page);
    await mockApi(page, { signedIn: true });
    // Registered after mockApi: answer only long after the 15s axios
    // timeout in tryRefresh() has already settled the boot.
    await page.route("**/api/v1/auth/refresh", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 30_000));
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
      });
    });

    const started = Date.now();
    await page.goto("/api-keys");

    await path(page).toBe("/login");
    expect(Date.now() - started).toBeLessThan(25_000);
    expect(refreshes.count).toBe(1);
  });
});
