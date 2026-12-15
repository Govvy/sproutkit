import { expect } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * The profile workspaces table offers Leave only outside single-workspace
 * mode. Rows come from the workspaces list mock; the default mock answers
 * `[]`, which would take the empty-state branch instead of the table.
 */

const row = (role: string) => ({
  id: "ws-1",
  name: "Acme Corp",
  slug: "acme-corp",
  role,
  joined_at: "2026-01-01T00:00:00Z",
});

const identityWithRole = (role: string, singleWorkspace: boolean) => ({
  ...IDENTITY,
  single_workspace: singleWorkspace,
  workspaces: [
    {
      id: "ws-1",
      name: "Acme Corp",
      slug: "acme-corp",
      role,
      permissions: ["*"],
    },
  ],
});

test("single-workspace non-owner sees no Leave button", async ({ page }) => {
  await mockApi(page, {
    signedIn: true,
    identity: identityWithRole("editor", true),
    lists: { workspaces: [row("editor")] },
  });
  await page.goto("/settings/profile/workspaces");

  await expect(page.getByRole("cell", { name: "Acme Corp" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Leave", exact: true })).toHaveCount(0);
});

test("single-workspace owner keeps the Owner cannot leave text", async ({ page }) => {
  await mockApi(page, {
    signedIn: true,
    identity: identityWithRole("owner", true),
    lists: { workspaces: [row("owner")] },
  });
  await page.goto("/settings/profile/workspaces");

  await expect(page.getByText("Owner cannot leave")).toBeVisible();
  await expect(page.getByRole("button", { name: "Leave", exact: true })).toHaveCount(0);
});

test("multi-workspace non-owner sees Leave and its confirm dialog", async ({ page }) => {
  await mockApi(page, {
    signedIn: true,
    identity: identityWithRole("editor", false),
    lists: { workspaces: [row("editor")] },
  });
  await page.goto("/settings/profile/workspaces");

  await page.getByRole("button", { name: "Leave", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Leave Acme Corp?")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("Leave Acme Corp?")).toHaveCount(0);
});
