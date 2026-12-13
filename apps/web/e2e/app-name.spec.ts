import { expect } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

// The e2e server runs without VITE_APP_NAME, so this pins the vite.config.ts default.
test("page title and logo alt text come from VITE_APP_NAME", async ({ page }) => {
  await mockApi(page, { signedIn: false });
  await page.goto("/login");
  await expect(page).toHaveTitle("SproutKit");
  await expect(page.getByRole("img", { name: "SproutKit" })).toBeVisible();
});
