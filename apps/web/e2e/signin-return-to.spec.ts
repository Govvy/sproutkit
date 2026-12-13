import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { mockApi, mockApiTwoFactor } from "./mock-api";

/**
 * A deep link opened while signed out is denied by the `Authenticated` guard in
 * src/App.tsx. The guard records what was asked for in `tf_return_to`, and
 * afterAuthRedirect() replays it once sign-in succeeds.
 *
 * Every API call is mocked, so no backend (and no DATABASE_URL) is needed.
 */
const path = (page: Page) => expect.poll(() => new URL(page.url()).pathname);
const origin = (page: Page) => new URL(page.url()).origin;
const returnTo = (page: Page) => page.evaluate(() => window.localStorage.getItem("tf_return_to"));

const signIn = async (page: Page) => {
  await page.getByLabel("Email").fill("e2e@example.com");
  await page.getByLabel("Password").fill("Passw0rd!23");
  await page.getByRole("button", { name: "Sign in" }).click();
};

test.describe("sign-in return-to", () => {
  test("a deep link denied by the guard is recorded and replayed after sign-in", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await page.goto("/api-keys?page=2");

    await path(page).toBe("/login");
    expect(await returnTo(page)).toBe("/api-keys?page=2");

    // mockApi establishes the session on POST /auth/login, so the follow-up
    // /auth/me is authenticated without flipping the mock before submitting.
    await signIn(page);

    await page.waitForURL(/\/api-keys/);
    const url = new URL(page.url());
    expect(url.pathname).toBe("/api-keys");
    expect(url.search).toBe("?page=2");
    // Consumed once, so a second sign-in cannot replay a stale destination.
    expect(await returnTo(page)).toBeNull();
  });

  test("a pending invitation outranks a recorded destination", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await page.goto("/api-keys?page=2");
    await path(page).toBe("/login");
    await page.evaluate(() => window.localStorage.setItem("tf_pending_invitation", "inv-token"));

    await signIn(page);

    await page.waitForURL(/\/invitations\/accept/);
    expect(new URL(page.url()).pathname).toBe("/invitations/accept");
    expect(new URL(page.url()).searchParams.get("token")).toBe("inv-token");
    // The loser must go too, or it fires at the next sign-in.
    expect(await returnTo(page)).toBeNull();
  });

  // Each destination a crafted link can record that the guard must refuse; why
  // it refuses them is documented once, on sameOriginPath. This table samples
  // the class for the browser path; sameOriginPath.test.ts pins the full list.
  for (const dest of [
    "//evil.example/x",
    "/\\evil.example/x",
    "/\tevil.example/x",
    "/\t/evil.example/x",
    "/\nevil.example/x",
    "/\revil.example/x",
  ]) {
    test(`a destination that only looks relative is dropped: ${JSON.stringify(dest)}`, async ({ page }) => {
      await mockApi(page, { signedIn: false });
      await page.goto("/api-keys?page=2");
      await path(page).toBe("/login");
      const appOrigin = origin(page);
      await page.evaluate((d) => window.localStorage.setItem("tf_return_to", d), dest);

      await signIn(page);

      // One assertion on the full href pins origin and pathname together.
      await expect.poll(() => page.url()).toBe(`${appOrigin}/`);
      expect(await returnTo(page)).toBeNull();
    });
  }

  test("signing in converges on the destination instead of looping", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    const navs: string[] = [];
    page.on("framenavigated", (frame) => {
      if (frame === page.mainFrame()) navs.push(frame.url());
    });

    await page.goto("/api-keys?page=2");
    await path(page).toBe("/login");
    await signIn(page);
    await page.waitForURL(/\/api-keys/);
    const settled = page.url();
    // Let any deferred guard render land before judging convergence.
    await page.waitForTimeout(1_000);

    expect(page.url()).toBe(settled);
    const isLogin = (u: string) => new URL(u).pathname === "/login";
    // A destination that rewrote itself would bounce back through /login.
    expect(navs.slice(navs.lastIndexOf(settled) + 1).filter(isLogin)).toEqual([]);
  });

  test("an explicit logout drops a recorded destination", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/");
    await page.evaluate(() => window.localStorage.setItem("tf_return_to", "/api-keys?page=2"));

    await page.getByRole("button", { name: /e2e@example\.com/ }).click();
    await page.getByRole("menuitem", { name: "Logout" }).click();

    await path(page).toBe("/login");
    expect(await returnTo(page)).toBeNull();
  });

  test("a 401 mid-session records the current page and replays it after sign-in", async ({ page }) => {
    await mockApi(page, { signedIn: true, revokeOn: ["/api-keys"] });
    await page.goto("/api-keys?page=2");

    // The revoked session signs the user out with a hard navigation, which a
    // router-state destination would not survive — hence storage.
    await path(page).toBe("/login");
    expect(await returnTo(page)).toBe("/api-keys?page=2");

    // The form submit establishes the session on POST /auth/login; flipping
    // the mock earlier would let the /login re-check restore it first.
    await signIn(page);

    await page.waitForURL(/\/api-keys/);
    expect(new URL(page.url()).pathname).toBe("/api-keys");
    expect(new URL(page.url()).search).toBe("?page=2");
    expect(await returnTo(page)).toBeNull();
  });

  test("a 2FA sign-in replays the destination a 401 recorded", async ({ page }) => {
    await mockApiTwoFactor(page, { signedIn: true, revokeOn: ["/api-keys"] });
    await page.goto("/api-keys?page=2");

    await path(page).toBe("/login");
    expect(await returnTo(page)).toBe("/api-keys?page=2");

    await signIn(page);
    await page.getByLabel("Two-factor code").fill("123456");
    await page.getByRole("button", { name: "Verify" }).click();

    await page.waitForURL(/\/api-keys/);
    expect(new URL(page.url()).pathname).toBe("/api-keys");
    expect(new URL(page.url()).search).toBe("?page=2");
    expect(await returnTo(page)).toBeNull();
  });

  test("an OAuth callback replays the recorded destination", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await page.goto("/login");
    // Seed what the guard records on a denial: the exchange POST does not
    // know which URL was asked for, so the test stands in for the guard.
    await page.evaluate(() => window.localStorage.setItem("tf_return_to", "/api-keys?page=2"));

    await page.goto("/oauth/callback?code=e2e-code");

    await page.waitForURL(/\/api-keys/);
    expect(new URL(page.url()).pathname).toBe("/api-keys");
    expect(new URL(page.url()).search).toBe("?page=2");
    expect(await returnTo(page)).toBeNull();
  });
});
