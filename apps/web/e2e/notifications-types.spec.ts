import { expect } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

/**
 * The profile Notifications section lists the types served by
 * `GET /notifications/types`, merged with the saved-channel keys.
 * `conversation_message` is served by the API but stays hidden (AC-2/AC-3);
 * a type saved but not served still renders (AC-4 merge fallback).
 */
test("notification types come from the API; conversation_message stays hidden", async ({ page }) => {
  await mockApi(page, {
    signedIn: true,
    lists: {
      "notifications/types": [
        { key: "workspace_invitation", label: "Workspace invitations" },
        { key: "conversation_message", label: "Conversation message" },
        { key: "zz_new_thing", label: "ZZ Thing" },
      ],
      "notifications/preferences": {
        channels: { member_joined: "email" },
        digest_enabled: true,
      },
    },
  });

  await page.goto("/settings/profile/notifications");

  // Positive controls first: the list rendered from the API response.
  await expect(page.getByText("ZZ Thing", { exact: true })).toBeVisible();
  await expect(page.getByText("Workspace invitations", { exact: true })).toBeVisible();
  await expect(
    page.getByText("When someone invites you to join a workspace.", { exact: true }),
  ).toBeVisible();
  // Saved-only type merges in with its web-side title/description.
  await expect(page.getByText("New members", { exact: true })).toBeVisible();
  await expect(page.getByLabel(/Daily digest/)).toBeChecked();

  await expect(page.getByText("Conversation message", { exact: true })).toHaveCount(0);
});
