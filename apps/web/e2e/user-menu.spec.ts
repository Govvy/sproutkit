import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * The user menu shows the Workspace Settings entry to a qualified workspace
 * admin in both modes: SINGLE_WORKSPACE does not hide it. The flag rides
 * /auth/me, so the mocked identity decides; the entry stays gated on the role
 * rule (isWorkspaceAdmin) when the flag is off and when it is on, and the
 * settings page itself re-checks that rule.
 */
const openUserMenu = async (page: Page) => {
  await page.getByRole("button", { name: /e2e@example\.com/ }).click();
  // Positive control first: a closed Radix menu renders no items at all, so
  // asserting a count of 0 before the menu is open would pass either way.
  await expect(page.getByRole("menuitem", { name: "Profile Settings" })).toBeVisible();
};

const workspaceSettings = (page: Page) =>
  page.getByRole("menuitem", { name: "Workspace Settings" });

const settingsNav = (page: Page) =>
  page.getByRole("navigation", { name: "Workspace Settings" });

test.describe("user menu", () => {
  test("single-workspace owner sees the entry, renames the workspace, and creates and edits a role", async ({
    page,
  }) => {
    const operator = {
      id: "role-operator",
      workspace_id: "ws-1",
      name: "operator",
      description: "Operates things",
      permissions: [],
      system: false,
    };
    const submitted: { method: string; pathname: string; body: string }[] = [];
    page.on("request", (request) => {
      const { pathname } = new URL(request.url());
      if (pathname.startsWith("/api/v1/") && request.method() !== "GET") {
        submitted.push({ method: request.method(), pathname, body: request.postData() ?? "" });
      }
    });
    await mockApi(page, {
      signedIn: true,
      identity: { ...IDENTITY, single_workspace: true },
      lists: { roles: [operator] },
    });
    await page.goto("/");
    await openUserMenu(page);

    await expect(workspaceSettings(page)).toBeVisible();
    await workspaceSettings(page).click();
    await expect(page).toHaveURL(/\/settings\/workspace\/general$/);

    // AC-2: the rename actually submits, not only renders.
    const nameInput = page.locator('input[placeholder="My workspace"]');
    await expect(nameInput).toHaveValue("Acme Corp");
    await nameInput.fill("Acme Renamed");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Workspace updated")).toBeVisible();
    expect(
      submitted.some(
        (r) =>
          r.method === "PATCH" &&
          r.pathname.endsWith("/workspaces/ws-1") &&
          r.body.includes("Acme Renamed"),
      ),
    ).toBeTruthy();

    // AC-2: creating a role submits and closes the dialog.
    await settingsNav(page).getByRole("link", { name: "Roles" }).click();
    await expect(page).toHaveURL(/\/settings\/workspace\/roles$/);
    await page.getByRole("button", { name: "New role" }).click();
    const createDialog = page.getByRole("dialog");
    await expect(createDialog.getByText("Create role")).toBeVisible();
    await createDialog.locator("#role-name-create").fill("auditor");
    await createDialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page.getByText("Create role")).toHaveCount(0);
    expect(
      submitted.some(
        (r) => r.method === "POST" && r.pathname.endsWith("/roles") && r.body.includes("auditor"),
      ),
    ).toBeTruthy();

    // AC-2: editing an existing role submits and closes the dialog.
    await page.getByRole("button", { name: "Edit operator" }).click();
    const editDialog = page.getByRole("dialog");
    await expect(editDialog.getByText("Edit role")).toBeVisible();
    await editDialog.locator("#role-name-edit").fill("operator-renamed");
    await editDialog.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText("Edit role")).toHaveCount(0);
    expect(
      submitted.some(
        (r) =>
          (r.method === "PUT" || r.method === "PATCH") &&
          r.pathname.endsWith("/roles/role-operator") &&
          r.body.includes("operator-renamed"),
      ),
    ).toBeTruthy();
  });

  test("the workspace settings entry stays for a workspace owner otherwise", async ({ page }) => {
    await mockApi(page, { signedIn: true, identity: { ...IDENTITY, single_workspace: false } });
    await page.goto("/");
    await openUserMenu(page);

    await expect(workspaceSettings(page)).toBeVisible();
  });

  test("a non-admin never sees the workspace settings entry", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      identity: {
        ...IDENTITY,
        is_superuser: false,
        permissions: [],
        workspaces: [{ id: "ws-1", name: "Acme Corp", slug: "acme-corp", role: "viewer" }],
      },
    });
    await page.goto("/");
    await openUserMenu(page);

    await expect(workspaceSettings(page)).toHaveCount(0);
  });

  // AC-4: an editor-like member (section permissions only, no qualifying rule)
  // gets no entry and access denied on a direct URL, in both modes.
  for (const singleWorkspace of [true, false]) {
    test(`an editor-like member gets no entry and access denied (single_workspace=${singleWorkspace})`, async ({
      page,
    }) => {
      await mockApi(page, {
        signedIn: true,
        identity: {
          ...IDENTITY,
          is_superuser: false,
          permissions: [],
          single_workspace: singleWorkspace,
          workspaces: [
            {
              id: "ws-1",
              name: "Acme Corp",
              slug: "acme-corp",
              role: "editor",
              permissions: ["member:read", "role:read"],
            },
          ],
        },
      });
      await page.goto("/");
      await openUserMenu(page);
      await expect(workspaceSettings(page)).toHaveCount(0);

      await page.goto("/settings/workspace/roles");
      await expect(page.getByText("Access denied")).toBeVisible();
    });
  }

  // AC-3: admitted by workspace:update only — entry visible, nav lists only
  // General, and a denied section URL redirects to General.
  test("workspace:update-only user sees only General and audit redirects there", async ({
    page,
  }) => {
    await mockApi(page, {
      signedIn: true,
      identity: {
        ...IDENTITY,
        is_superuser: false,
        permissions: [],
        single_workspace: true,
        workspaces: [
          {
            id: "ws-1",
            name: "Acme Corp",
            slug: "acme-corp",
            role: "custom",
            permissions: ["workspace:update"],
          },
        ],
      },
    });
    await page.goto("/");
    await openUserMenu(page);
    await expect(workspaceSettings(page)).toBeVisible();
    await workspaceSettings(page).click();
    await expect(page).toHaveURL(/\/settings\/workspace\/general$/);

    await expect(settingsNav(page).getByRole("link", { name: "General" })).toBeVisible();
    for (const label of ["Roles", "Users", "Jobs", "Audit Log"]) {
      await expect(settingsNav(page).getByRole("link", { name: label })).toHaveCount(0);
    }

    await page.goto("/settings/workspace/audit");
    await expect(page).toHaveURL(/\/settings\/workspace\/general$/);
  });
});
