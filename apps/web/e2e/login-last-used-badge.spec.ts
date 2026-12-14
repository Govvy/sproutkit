import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { ACCESS_TOKEN, mockApi, mockApiTwoFactor } from "./mock-api";

/**
 * The "Last used" badge on /login (issue #1870): successful completions set
 * `tf_last_signin_method`, failed/cancelled attempts do not, and a stored
 * value that `/auth/config` no longer lists is removed instead of badged.
 *
 * Every API call is mocked. The provider list is overridden after `mockApi`
 * (later handlers win, as in oauth-callback.spec.ts), and the provider
 * authorize hop is answered with a redirect to the callback page — the
 * click records the pending provider, the exchange completes it.
 */
const LAST_KEY = "tf_last_signin_method";
const PENDING_KEY = "tf_pending_signin_method";
const BOTH_PROVIDERS = [
  { id: "google", display_name: "Google" },
  { id: "github", display_name: "GitHub" },
];

const stored = (page: Page, key: string) =>
  page.evaluate((k) => window.localStorage.getItem(k), key);

async function overrideConfig(
  page: Page,
  providers: { id: string; display_name: string }[],
  passwordEnabled: () => boolean = () => true,
) {
  await page.route("**/api/v1/auth/config", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        registration_enabled: true,
        password_enabled: passwordEnabled(),
        oauth_enabled: true,
        providers,
      }),
    });
  });
}

/** The authorize hop leaves the SPA; answer it with the provider redirect. */
async function authorizeRedirect(page: Page, providerId: string, target: string) {
  await page.route(`**/api/v1/auth/oauth/${providerId}/authorize`, async (route) => {
    const origin = new URL(route.request().url()).origin;
    await route.fulfill({
      status: 302,
      headers: { location: `${origin}${target}` },
      body: "",
    });
  });
}

const signInPassword = async (page: Page, password = "Passw0rd!23") => {
  await page.getByLabel("Email").fill("e2e@example.com");
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
};

/** Signed-in home settles, then an explicit logout lands back on /login. */
async function logoutToLogin(page: Page) {
  await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
  await page.getByRole("button", { name: /e2e@example\.com/ }).click();
  await page.getByRole("menuitem", { name: "Logout" }).click();
  await page.waitForURL(/\/login$/);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
}

const rowOf = (page: Page, name: string) => page.getByRole("button", { name }).locator("..");

test.describe("last-used sign-in badge", () => {
  test("a provider sign-in badges that provider only, and survives logout (AC-1/AC-3/AC-8)", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await overrideConfig(page, BOTH_PROVIDERS);
    await authorizeRedirect(page, "google", "/oauth/callback?code=e2e-google-code");

    await page.goto("/login");
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);

    await page.getByRole("button", { name: "Continue with Google" }).click();
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBe("google");
    expect(await stored(page, PENDING_KEY)).toBeNull();

    await logoutToLogin(page);
    await expect(page.getByText("Last used")).toHaveCount(1);
    await expect(rowOf(page, "Continue with Google")).toContainText("Last used");
    await expect(rowOf(page, "Continue with GitHub")).not.toContainText("Last used");
    await expect(rowOf(page, "Sign in")).not.toContainText("Last used");
  });

  test("a password sign-in badges the password option only (AC-2/AC-8)", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await overrideConfig(page, BOTH_PROVIDERS);

    await page.goto("/login");
    await expect(page.getByText("Last used")).toHaveCount(0);
    await signInPassword(page);
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBe("password");

    await logoutToLogin(page);
    await expect(page.getByText("Last used")).toHaveCount(1);
    await expect(rowOf(page, "Sign in")).toContainText("Last used");
    await expect(rowOf(page, "Continue with Google")).not.toContainText("Last used");
  });

  test("a password sign-in completed through 2FA badges password (AC-2)", async ({ page }) => {
    await mockApiTwoFactor(page, { signedIn: false });
    await overrideConfig(page, BOTH_PROVIDERS);

    await page.goto("/login");
    await signInPassword(page);
    await expect(page.getByLabel("Two-factor code")).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBeNull();
    await page.getByLabel("Two-factor code").fill("123456");
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBe("password");

    await logoutToLogin(page);
    await expect(rowOf(page, "Sign in")).toContainText("Last used");
    await expect(rowOf(page, "Continue with Google")).not.toContainText("Last used");
  });

  test("a provider sign-in parked for 2FA badges the provider, not password (AC-7)", async ({ page }) => {
    const api = await mockApi(page, { signedIn: false });
    await overrideConfig(page, BOTH_PROVIDERS);
    await authorizeRedirect(page, "google", "/oauth/callback?code=e2e-google-code");
    // The exchange parks for 2FA; the verify accepts only 123456 (AC-6: a
    // wrong code leaves the completed value unchanged).
    await page.route("**/api/v1/auth/oauth/token", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ two_factor_required: true, challenge_token: "e2e-challenge" }),
      });
    });
    await page.route("**/api/v1/auth/2fa/login", async (route) => {
      const { code } = route.request().postDataJSON() as { code: string };
      if (code !== "123456") {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "invalid code" }),
        });
        return;
      }
      api.signIn();
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
      });
    });

    await page.goto("/login");
    await page.getByRole("button", { name: "Continue with Google" }).click();
    await expect(page.getByLabel("Two-factor code")).toBeVisible();
    // Pending survives the exchange's twoFactor return; nothing completed yet.
    expect(await stored(page, PENDING_KEY)).toBe("google");
    expect(await stored(page, LAST_KEY)).toBeNull();

    await page.getByLabel("Two-factor code").fill("000000");
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByText("Verification failed. Try again.")).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBeNull();

    await page.getByLabel("Two-factor code").fill("123456");
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBe("google");
    expect(await stored(page, PENDING_KEY)).toBeNull();

    await logoutToLogin(page);
    await expect(page.getByText("Last used")).toHaveCount(1);
    await expect(rowOf(page, "Continue with Google")).toContainText("Last used");
    await expect(rowOf(page, "Sign in")).not.toContainText("Last used");
  });

  test("failed and cancelled attempts set no badge; cancelled provider then password badges password (AC-6)", async ({ page }) => {
    const api = await mockApi(page, { signedIn: false });
    await overrideConfig(page, BOTH_PROVIDERS);
    await page.route("**/api/v1/auth/login", async (route) => {
      const { password } = route.request().postDataJSON() as { password: string };
      if (password !== "Passw0rd!23") {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Incorrect email or password" }),
        });
        return;
      }
      api.signIn();
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
      });
    });
    // The provider cancels and sends the browser back to /login with an error.
    await authorizeRedirect(page, "google", "/login?error=provider_cancelled");

    await page.goto("/login");
    await signInPassword(page, "WrongPass1!");
    await expect(page.getByText("Incorrect email or password")).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);
    expect(await stored(page, LAST_KEY)).toBeNull();

    await page.getByRole("button", { name: "Continue with Google" }).click();
    await expect(page.getByText("Sign-in failed.")).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);
    expect(await stored(page, LAST_KEY)).toBeNull();
    expect(await stored(page, PENDING_KEY)).toBe("google");

    await signInPassword(page);
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBe("password");
    expect(await stored(page, PENDING_KEY)).toBeNull();

    await logoutToLogin(page);
    await expect(rowOf(page, "Sign in")).toContainText("Last used");
    await expect(rowOf(page, "Continue with Google")).not.toContainText("Last used");
  });

  test("a stale stored method renders no badge and its key is removed (AC-4/AC-5)", async ({ page }) => {
    let passwordEnabled = true;
    await mockApi(page, { signedIn: false });
    await overrideConfig(page, [{ id: "github", display_name: "GitHub" }], () => passwordEnabled);

    await page.goto("/login");
    await expect(page.getByRole("button", { name: "Continue with GitHub" })).toBeVisible();

    // Provider no longer in /auth/config.
    await page.evaluate((k) => window.localStorage.setItem(k, "google"), LAST_KEY);
    await page.reload();
    await expect(page.getByRole("button", { name: "Continue with GitHub" })).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);
    await expect.poll(() => stored(page, LAST_KEY)).toBeNull();

    // Password while password_enabled is false.
    passwordEnabled = false;
    await page.evaluate((k) => window.localStorage.setItem(k, "password"), LAST_KEY);
    await page.reload();
    await expect(page.getByRole("button", { name: "Continue with GitHub" })).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);
    await expect.poll(() => stored(page, LAST_KEY)).toBeNull();

    // Unknown stored value.
    passwordEnabled = true;
    await page.evaluate((k) => window.localStorage.setItem(k, "bogus"), LAST_KEY);
    await page.reload();
    await expect(page.getByRole("button", { name: "Continue with GitHub" })).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);
    await expect.poll(() => stored(page, LAST_KEY)).toBeNull();

    // A valid value badges, and clearing the key removes the badge.
    await page.evaluate((k) => window.localStorage.setItem(k, "github"), LAST_KEY);
    await page.reload();
    await expect(rowOf(page, "Continue with GitHub")).toContainText("Last used");
    await page.evaluate((k) => window.localStorage.removeItem(k), LAST_KEY);
    await page.reload();
    await expect(page.getByRole("button", { name: "Continue with GitHub" })).toBeVisible();
    await expect(page.getByText("Last used")).toHaveCount(0);
  });

  test("a transient /auth/config failure retains the badge key; a successful load badges it (#2029 R1)", async ({ page }) => {
    let configFails = true;
    await mockApi(page, { signedIn: false });
    await page.route("**/api/v1/auth/config", async (route) => {
      if (configFails) {
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ detail: "config unavailable" }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          registration_enabled: true,
          password_enabled: true,
          oauth_enabled: true,
          providers: BOTH_PROVIDERS,
        }),
      });
    });

    await page.goto("/login");
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    await page.evaluate((k) => window.localStorage.setItem(k, "google"), LAST_KEY);
    await page.reload();
    // The empty fallback config has settled once the registration footer is
    // gone; the stored key must survive it and no badge may render.
    await expect(page.getByRole("link", { name: "Register" })).toHaveCount(0);
    await expect(page.getByText("Last used")).toHaveCount(0);
    expect(await stored(page, LAST_KEY)).toBe("google");

    configFails = false;
    await page.reload();
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeVisible();
    await expect(rowOf(page, "Continue with Google")).toContainText("Last used");
    expect(await stored(page, LAST_KEY)).toBe("google");
  });

  test("cancelled provider then password through 2FA badges password, not the provider (#2029 R2)", async ({ page }) => {
    await mockApiTwoFactor(page, { signedIn: false });
    await overrideConfig(page, BOTH_PROVIDERS);
    // The provider cancels and sends the browser back to /login with an error.
    await authorizeRedirect(page, "google", "/login?error=provider_cancelled");

    await page.goto("/login");
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeVisible();
    await page.getByRole("button", { name: "Continue with Google" }).click();
    await expect(page.getByText("Sign-in failed.")).toBeVisible();
    expect(await stored(page, PENDING_KEY)).toBe("google");
    expect(await stored(page, LAST_KEY)).toBeNull();

    // Password submit overwrites the parked provider pending before the
    // challenge, so the 2FA completion badges password (AC-6 variant).
    await signInPassword(page);
    await expect(page.getByLabel("Two-factor code")).toBeVisible();
    expect(await stored(page, PENDING_KEY)).toBe("password");
    expect(await stored(page, LAST_KEY)).toBeNull();

    await page.getByLabel("Two-factor code").fill("123456");
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(await stored(page, LAST_KEY)).toBe("password");
    expect(await stored(page, PENDING_KEY)).toBeNull();

    await logoutToLogin(page);
    await expect(page.getByText("Last used")).toHaveCount(1);
    await expect(rowOf(page, "Sign in")).toContainText("Last used");
    await expect(rowOf(page, "Continue with Google")).not.toContainText("Last used");
  });
});
