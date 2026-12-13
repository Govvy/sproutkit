import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

/**
 * Support-user designation (#2006) over the #2005 API: designate calls
 * POST `members/{id}/designate-support` for an active member only (the API
 * answers 409 `member_not_designatable` otherwise), and undesignate calls
 * POST `members/{id}/undesignate-support` on any designated row, suspended
 * included. The mock flips its own fixture on POST, so the list refetch after
 * success shows the toggled state, as a page reload would.
 */

const member = (
  id: string,
  email: string,
  status: string,
  is_support_user: boolean,
) => ({
  id: `user-${id}`,
  email,
  display_name: email,
  first_name: "Member",
  last_name: id,
  membership_id: `mem-${id}`,
  role_id: "role-admin",
  role: "admin",
  status,
  is_support_user,
  joined_at: "2026-01-01T00:00:00Z",
});

// A manager (admin role name) whose `member:update` is explicit: neither
// `"*"` nor superuser, so the gate under test is the permission, not a bypass.
const identity = (permissions: string[]) => ({
  id: "user-1",
  email: "manager@example.com",
  display_name: "Manager",
  profile: {
    id: "profile-1",
    user_id: "user-1",
    first_name: "Manager",
    last_name: "User",
    custom_data: {},
  },
  is_superuser: false,
  permissions,
  workspaces: [{ id: "ws-1", name: "Acme Corp", slug: "acme-corp", role: "admin" }],
  single_workspace: true,
});

const roles = [
  {
    id: "role-admin",
    workspace_id: "ws-1",
    name: "admin",
    permissions: [],
    system: false,
  },
];

const row = (page: Page, email: string) => page.getByRole("row").filter({ hasText: email });

test.describe("support-user designation on the members page", () => {
  test("a member:update holder designates and undesignates, including a suspended designee", async ({
    page,
  }) => {
    const plain = member("1", "plain@example.com", "active", false);
    const suspended = member("2", "suspended@example.com", "suspended", true);
    const invited = member("3", "invited@example.com", "invited", false);
    await mockApi(page, {
      signedIn: true,
      identity: identity(["member:read", "member:update", "member:create", "role:read"]),
      lists: { members: [plain, suspended, invited], roles },
    });
    const posts: string[] = [];
    await page.route("**/api/v1/members/mem-1/designate-support", async (route) => {
      posts.push(route.request().url());
      plain.is_support_user = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "mem-1", is_support_user: true }),
      });
    });
    await page.route("**/api/v1/members/mem-2/undesignate-support", async (route) => {
      posts.push(route.request().url());
      suspended.is_support_user = false;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "mem-2", is_support_user: false }),
      });
    });
    await page.goto("/members");

    const plainRow = row(page, "plain@example.com");
    const suspendedRow = row(page, "suspended@example.com");
    const invitedRow = row(page, "invited@example.com");
    // The anchors: the gate passed, so the plain row is offered Designate.
    await expect(plainRow.getByRole("button", { name: "Designate support user" })).toBeVisible();
    await expect(plainRow.getByText("Support user", { exact: true })).toHaveCount(0);
    await expect(plainRow.getByRole("button", { name: "Remove support user" })).toHaveCount(0);

    // A suspended designee keeps its badge and the Remove affordance.
    await expect(suspendedRow.getByText("Support user", { exact: true })).toBeVisible();
    await expect(suspendedRow.getByRole("button", { name: "Remove support user" })).toBeVisible();
    await expect(suspendedRow.getByRole("button", { name: "Designate support user" })).toHaveCount(0);

    // An invited member cannot be designated (the API would 409).
    await expect(invitedRow.getByRole("button", { name: "Designate support user" })).toHaveCount(0);
    await expect(invitedRow.getByRole("button", { name: "Remove support user" })).toHaveCount(0);

    await plainRow.getByRole("button", { name: "Designate support user" }).click();
    await expect(page.getByText("Member designated as support user", { exact: true })).toBeVisible();
    await expect(plainRow.getByText("Support user", { exact: true })).toBeVisible();
    await expect(plainRow.getByRole("button", { name: "Remove support user" })).toBeVisible();
    await expect(plainRow.getByRole("button", { name: "Designate support user" })).toHaveCount(0);

    await suspendedRow.getByRole("button", { name: "Remove support user" }).click();
    await expect(page.getByText("Support designation removed", { exact: true })).toBeVisible();
    await expect(suspendedRow.getByText("Support user", { exact: true })).toHaveCount(0);
    await expect(suspendedRow.getByRole("button", { name: "Remove support user" })).toHaveCount(0);

    expect(posts).toHaveLength(2);
    expect(posts[0]).toContain("/members/mem-1/designate-support");
    expect(posts[1]).toContain("/members/mem-2/undesignate-support");
  });

  test("a viewer without member:update is offered no designation control", async ({ page }) => {
    const plain = member("1", "plain@example.com", "active", false);
    await mockApi(page, {
      signedIn: true,
      identity: identity(["member:read", "role:read"]),
      lists: { members: [plain], roles },
    });
    await page.goto("/members");

    const plainRow = row(page, "plain@example.com");
    await expect(plainRow).toBeVisible();
    await expect(plainRow.getByRole("button", { name: "Designate support user" })).toHaveCount(0);
    await expect(plainRow.getByRole("button", { name: "Remove support user" })).toHaveCount(0);
  });
});
