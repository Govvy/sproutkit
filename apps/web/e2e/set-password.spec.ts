import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * In-app set password (#1872): a passwordless signed-in user sets a first
 * password from their own profile security page; a user who already has one
 * keeps the change form. Every API call is mocked, so these run against the
 * dev server with no backend.
 *
 * Spec-local routes are registered after `mockApi` on purpose — Playwright
 * runs the most recently added matching handler first, so only the named
 * URLs are intercepted here (the security-2fa-copy.spec.ts pattern).
 */

const PASSWORDLESS = { ...IDENTITY, password_set: false };

/** Fulfill a JSON reply from a spec-local route registered after mockApi. */
const reply = (route: import("playwright/test").Route, status: number, body: unknown) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

/**
 * The member editor's delegated read for `user-9`, a member other than the
 * signed-in IDENTITY (user-1) — mirrors member-settings.spec.ts.
 */
async function mockTargetProfile(page: Page) {
  await page.route("**/api/v1/users/user-9/profile", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ first_name: "Target", last_name: "Member" }),
    })
  );
}

test("passwordless user sets a password and lands on the changed badge", async ({ page }) => {
  let revoked = false;
  let postedBody: unknown = null;
  await mockApi(page, { signedIn: true, identity: PASSWORDLESS });
  // After the set every session is revoked server-side, so refresh must
  // fail or the /login boot would bounce the badge page back home.
  await page.route("**/api/v1/auth/refresh", async (route) => {
    if (revoked) return reply(route, 401, { detail: "session revoked" });
    return route.fallback();
  });
  await page.route("**/api/v1/auth/set-password", async (route) => {
    postedBody = route.request().postDataJSON();
    revoked = true;
    return route.fulfill({ status: 204, body: "" });
  });

  await page.goto("/settings/profile/security");

  // Set form only: no current-password field, no change submit.
  await expect(page.locator("#set-new")).toBeVisible();
  await expect(page.locator("#set-confirm")).toBeVisible();
  await expect(page.locator("#change-current")).toHaveCount(0);
  await expect(page.locator("#change-new")).toHaveCount(0);
  const submit = page.getByRole("button", { name: "Set password" });
  await expect(submit).toBeVisible();

  // A mismatched confirmation blocks submission with the inline message.
  await page.locator("#set-new").fill("Newpass123!");
  await page.locator("#set-confirm").fill("Otherpass1!");
  await expect(page.getByText("Passwords do not match.")).toBeVisible();
  await expect(submit).toBeDisabled();

  await page.locator("#set-confirm").fill("Newpass123!");
  await expect(submit).toBeEnabled();
  await submit.click();

  // Exactly {new_password} is posted (no current password, no code).
  await expect.poll(() => postedBody).toEqual({ new_password: "Newpass123!" });
  await page.waitForURL(/\/login\?password_changed=1$/);
  await expect(
    page.getByText("Password changed — sign in with your new password")
  ).toBeVisible();
});

test("user with a password sees the change form and no set form", async ({ page }) => {
  await mockApi(page, { signedIn: true, identity: { ...IDENTITY, password_set: true } });
  await page.goto("/settings/profile/security");

  await expect(page.locator("#change-current")).toBeVisible();
  await expect(page.locator("#change-new")).toBeVisible();
  await expect(page.locator("#set-new")).toHaveCount(0);
  await expect(page.locator("#set-confirm")).toHaveCount(0);
});

test("a server refusal surfaces its detail and keeps the form", async ({ page }) => {
  await mockApi(page, { signedIn: true, identity: PASSWORDLESS });
  await page.route("**/api/v1/auth/set-password", async (route) =>
    reply(route, 403, { detail: "password login is disabled", code: "password_login_disabled" })
  );

  await page.goto("/settings/profile/security");
  await page.locator("#set-new").fill("Newpass123!");
  await page.locator("#set-confirm").fill("Newpass123!");
  await page.getByRole("button", { name: "Set password" }).click();

  await expect(page.getByText("password login is disabled")).toBeVisible();
  await expect(page.locator("#set-new")).toBeVisible();
  await expect(page).toHaveURL(/\/settings\/profile\/security$/);
});

test("two-factor on adds the code field and gates the submit on it", async ({ page }) => {
  await mockApi(page, { signedIn: true, identity: PASSWORDLESS });
  let statusHits = 0;
  await page.route("**/api/v1/auth/2fa/status*", async (route) => {
    statusHits += 1;
    return reply(route, 200, { enabled: true });
  });

  await page.goto("/settings/profile/security");
  await page.locator("#set-new").fill("Newpass123!");
  await page.locator("#set-confirm").fill("Newpass123!");

  const submit = page.getByRole("button", { name: "Set password" });
  await expect(page.locator("#set-code")).toBeVisible();
  await expect(submit).toBeDisabled();
  await page.locator("#set-code").fill("12345");
  await expect(submit).toBeDisabled();
  await page.locator("#set-code").fill("123456");
  await expect(submit).toBeEnabled();
  expect(statusHits).toBeGreaterThan(0);
});

test("another user's security tab shows no self-service set/change form", async ({ page }) => {
  // AC-13 (scoped per plan-check F1): the *admin* "Set password" card in the
  // member editor is pre-existing delegated behaviour and stays; what must
  // never appear there is the account owner's self-service forms. The
  // selectors are the self-service ids (#set-*, #change-*), not the shared
  // "Set password" text the admin card also uses.
  await mockApi(page, { signedIn: true, identity: PASSWORDLESS });
  await mockTargetProfile(page);

  await page.goto("/users/user-9/settings/security");

  // The admin card is untouched...
  await expect(page.locator("#member-new-password")).toBeVisible();
  // ...and no self-service form is reachable here, even though the signed-in
  // identity above is passwordless (membership must not leak the card).
  await expect(page.locator("#set-new")).toHaveCount(0);
  await expect(page.locator("#set-confirm")).toHaveCount(0);
  await expect(page.locator("#change-current")).toHaveCount(0);
  await expect(page.locator("#change-new")).toHaveCount(0);
});
