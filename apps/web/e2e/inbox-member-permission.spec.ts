import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * A user who can message but lacks `member:read` must not see the members
 * endpoint's 403 as an error toast from any Inbox member fetch: the
 * mentionable-people query on the messages tab, the compose participant
 * picker, or the edit-recipients dialog (reachable with `message:update`).
 * The member lists simply stay empty. The API still refuses the request;
 * only the web surfacing changes (#2004).
 */

const CONVERSATION = {
  id: "conv-1",
  workspace_id: "ws-1",
  title: "Release plan",
  created_by_user_id: "user-1",
  last_message_at: "2026-01-02T10:00:00Z",
  last_message_preview: "shipping Friday",
  unread_count: 0,
  is_archived: false,
  participants: [],
  created_at: "2026-01-01T09:00:00Z",
  updated_at: "2026-01-02T10:00:00Z",
};

const MESSAGING_PERMISSIONS = ["message:read", "message:create", "message:update"];

// No `member:read` and no `*`: `message:update` keeps the edit-recipients
// open-gate passing, so that dialog's member fetch is exercised too.
const NO_MEMBER_READ = {
  ...IDENTITY,
  is_superuser: false,
  permissions: MESSAGING_PERMISSIONS,
  workspaces: [{ ...IDENTITY.workspaces[0], role: "member", permissions: MESSAGING_PERMISSIONS }],
};

const MEMBER = {
  id: "user-2",
  email: "member@example.com",
  display_name: "Member",
  first_name: "Member",
  last_name: "One",
  membership_id: "mem-1",
  role_id: "2",
  role: "admin",
  status: "active",
  joined_at: "2026-01-01T00:00:00Z",
};

/**
 * Answer every members list call with the backend's refusal, counting the
 * attempts so a test cannot pass on a fetch that never fired.
 */
async function forbidMembers(page: Page) {
  const attempts = { count: 0 };
  await page.route("**/api/v1/members**", async (route) => {
    attempts.count += 1;
    await route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({ detail: "missing permission: member:read" }),
    });
  });
  return attempts;
}

/**
 * Snapshot (not poll) the error-toast count inside the toast's lifetime:
 * the fetch has answered, refine's notification effect has had time to
 * mount, and sonner's ~4s default duration has not yet dismissed it. A
 * polling `toHaveCount(0)` would pass pre-fix once the toast expires.
 */
async function expectNoMemberPermissionToast(page: Page, attempts: { count: number }) {
  await expect.poll(() => attempts.count).toBeGreaterThan(0);
  await page.waitForTimeout(1_500);
  const errorToasts = page.locator('[data-sonner-toast][data-type="error"]');
  expect(await errorToasts.count()).toBe(0);
  expect(await page.getByText("missing permission: member:read").count()).toBe(0);
}

test.describe("inbox member fetches without member:read", () => {
  test("opening a conversation shows no member:read error and the thread still loads", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      identity: NO_MEMBER_READ,
      lists: { conversations: [CONVERSATION] },
    });
    const attempts = await forbidMembers(page);

    await page.goto("/inbox");
    await page.getByRole("button", { name: /Release plan/ }).click();

    await expect(page.getByRole("heading", { name: "Release plan" })).toBeVisible();
    await expect(page.getByText("No messages yet.")).toBeVisible();
    await expectNoMemberPermissionToast(page, attempts);
  });

  test("the compose dialog shows no member:read error and an empty picker", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      identity: NO_MEMBER_READ,
      lists: { conversations: [CONVERSATION] },
    });
    const attempts = await forbidMembers(page);

    await page.goto("/inbox");
    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await expect(dialog.getByRole("heading", { name: "New conversation" })).toBeVisible();

    await dialog.getByRole("combobox").click();
    // Page-scoped and attached, not visible: the popover content portals
    // outside the dialog DOM node, and the cmdk list node is not reliably
    // reported visible headlessly even when rendered open.
    await expect(page.getByText("No other members found.")).toBeAttached();
    await expectNoMemberPermissionToast(page, attempts);
  });

  test("the edit-recipients dialog shows no member:read error", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      identity: NO_MEMBER_READ,
      lists: { conversations: [CONVERSATION] },
    });
    const attempts = await forbidMembers(page);

    await page.goto("/inbox");
    await page.getByRole("button", { name: /Release plan/ }).click();
    await expect(page.getByRole("heading", { name: "Release plan" })).toBeVisible();
    await page.getByRole("button", { name: "Edit recipients", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Edit recipients" })).toBeVisible();

    await expectNoMemberPermissionToast(page, attempts);
  });

  test("a user with member:read still gets the compose participant picker", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { members: [MEMBER] } });

    await page.goto("/inbox");
    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await dialog.getByRole("combobox").click();

    // Page-scoped: the popover content portals outside the dialog DOM node.
    await expect(page.getByRole("option", { name: /member@example\.com/ })).toBeAttached();
  });
});
