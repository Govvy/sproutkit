import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { ACCESS_TOKEN, mockApi } from "./mock-api";

/**
 * RegisterPage shows an API rejection inline, as one readable sentence, and
 * raises no toast (#1781). Before the fix a 422 reached the user as a toast of
 * raw Pydantic JSON that covered the Register button, and the inline message
 * never rendered.
 *
 * Registered after `mockApi` on purpose — Playwright runs the most recently
 * added matching handler first, so only `/auth/register` is intercepted.
 */
const REASON =
  "The part after the @-sign is a special-use or reserved name that cannot be used with email.";

const fillAndSubmit = async (page: Page, email: string) => {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Ada");
  await page.getByLabel("Last name").fill("Lovelace");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("correct-horse-battery");
  await page.getByRole("button", { name: "Register" }).click();
};

test.describe("register errors", () => {
  test("a 422 shows one readable sentence inline, with no JSON and no toast", async ({ page }) => {
    await mockApi(page, { signedIn: false });
    await page.route("**/api/v1/auth/register", (route) =>
      route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({
          detail: [
            {
              type: "value_error",
              loc: ["body", "email"],
              msg: `value is not a valid email address: ${REASON}`,
              input: "ada@acme.test",
              ctx: { reason: REASON },
            },
          ],
          code: "validation_error",
        }),
      }),
    );
    await fillAndSubmit(page, "ada@acme.test");

    const alert = page.getByRole("alert").filter({ hasText: REASON });
    await expect(alert).toHaveText(`value is not a valid email address: ${REASON}`);
    // Snapshot, not poll, inside sonner's ~4s toast lifetime: a polling
    // toHaveCount(0) would pass once a pre-fix toast had expired.
    await page.waitForTimeout(1_500);
    expect(await page.locator("[data-sonner-toast]").count()).toBe(0);
    expect(await page.getByText('"loc"').count()).toBe(0);
    await expect(page.getByRole("button", { name: "Register" })).toBeEnabled();
  });

  test("a successful registration leaves the form for the app", async ({ page }) => {
    const { signIn } = await mockApi(page, { signedIn: false });
    await page.route("**/api/v1/auth/register", (route) => {
      signIn();
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
      });
    });
    await fillAndSubmit(page, "ada@example.com");

    await expect(page).not.toHaveURL(/\/(register|login)(\?|$)/);
    expect(await page.locator('[data-sonner-toast][data-type="error"]').count()).toBe(0);
  });
});
