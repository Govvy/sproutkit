import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { ACCESS_TOKEN, IDENTITY, mockApi } from "./mock-api";

/**
 * The request that starts a sign-in must not carry the outgoing session's
 * workspace scope. The axios interceptor reads the active id synchronously and
 * falls back to `tf_identity` + `tf_workspace_id:<user>` in localStorage, so an
 * outgoing selection reaches the wire even on a cold page load with no
 * in-memory session.
 *
 * login and register POST through raw fetch with a fixed header set, so the two
 * paths that go through httpClient are covered here: the 2FA verify POST and the
 * OAuth code exchange.
 *
 * Every API call is mocked, so no backend (and no DATABASE_URL) is needed.
 */
const OUTGOING_USER = "user-outgoing";
const OUTGOING_WORKSPACE = "ws-outgoing";

const path = (page: Page) => expect.poll(() => new URL(page.url()).pathname);

/**
 * A previous sign-in left its workspace selection in localStorage. Nothing has
 * hydrated it into memory, which is exactly the cold-load shape the
 * interceptor's store fallback exists for.
 */
function seedOutgoingSelection(page: Page) {
  return page.addInitScript(
    ({ userId, workspaceId }) => {
      window.localStorage.setItem(
        "tf_identity",
        JSON.stringify({ id: userId, email: "outgoing@example.com", workspaces: [] }),
      );
      window.localStorage.setItem(`tf_workspace_id:${userId}`, workspaceId);
    },
    { userId: OUTGOING_USER, workspaceId: OUTGOING_WORKSPACE },
  );
}

function recordAuthRequests(page: Page) {
  const authRequests: { path: string; workspace: string | undefined }[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/v1/auth/")) {
      authRequests.push({ path: url.pathname, workspace: request.headers()["x-workspace-id"] });
    }
  });
  return authRequests;
}

/**
 * The credential POST carries no workspace header, and neither does anything
 * after it in the round trip. Boot traffic before the sign-in was requested is
 * out of scope: nothing has signed out yet at that point.
 */
function expectNoOutgoingWorkspace(
  authRequests: { path: string; workspace: string | undefined }[],
  credentialPath: string,
) {
  const credentialPost = authRequests.findIndex((r) => r.path === credentialPath);
  expect(credentialPost).toBeGreaterThanOrEqual(0);
  expect(authRequests[credentialPost].workspace).toBeUndefined();
  expect(authRequests.slice(credentialPost).filter((r) => r.workspace === OUTGOING_WORKSPACE)).toEqual([]);
}

test.describe("sign-in credential requests", () => {
  test("the 2FA verify POST carries no workspace header from the outgoing session", async ({ page }) => {
    const api = await mockApi(page, { signedIn: false });
    await seedOutgoingSelection(page);
    const authRequests = recordAuthRequests(page);
    // Registered after mockApi, so it takes precedence over its catch-all.
    // The verify POST establishes the session (flipped here, on success),
    // so the /auth/me it is followed by is already authenticated.
    await page.route("**/api/v1/auth/2fa/login", (route) => {
      api.signIn();
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
      });
    });

    await page.goto("/login?challenge=chal-123");
    await path(page).toBe("/login");
    await page.getByLabel("Two-factor code").fill("123456");
    await page.getByRole("button", { name: "Verify" }).click();

    await path(page).not.toBe("/login");
    expectNoOutgoingWorkspace(authRequests, "/api/v1/auth/2fa/login");
  });

  test("the OAuth code exchange carries no workspace header from the outgoing session", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: false });
    await seedOutgoingSelection(page);
    const authRequests = recordAuthRequests(page);

    await page.goto("/oauth/callback?code=code-123");

    // The exchange stores the access token and lands on the dashboard, so the
    // code was redeemed.
    await path(page).not.toBe("/oauth/callback");
    expectNoOutgoingWorkspace(authRequests, "/api/v1/auth/oauth/token");
    // The code is single-use: a second POST would race the first and report an
    // expired code, so exactly one exchange must leave the callback page.
    expect(authRequests.filter((r) => r.path === "/api/v1/auth/oauth/token")).toHaveLength(1);
  });
});

/**
 * Cold-load variants (#1913, PC-1/PC-2): the credential-POST tests above cover
 * sign-in paths, where resetSessionState clears the outgoing selection. A
 * cold load has no such reset: the interceptor's store fallback and the
 * workspace context's auto-select read localStorage directly, so a previous
 * session's selection reaches the wire on workspace-free pages too.
 */
const STALE_WORKSPACE = "ws-outgoing";

function seedSelection(
  page: Page,
  { userId, workspaceId, identityWorkspaces }: {
    userId: string;
    workspaceId: string;
    identityWorkspaces: { id: string; name: string; slug: string; role: string }[];
  },
) {
  return page.addInitScript(
    ({ userId, workspaceId, identityWorkspaces }) => {
      window.localStorage.setItem(
        "tf_identity",
        JSON.stringify({ id: userId, email: "previous@example.com", workspaces: identityWorkspaces }),
      );
      window.localStorage.setItem(`tf_workspace_id:${userId}`, workspaceId);
    },
    { userId, workspaceId, identityWorkspaces },
  );
}

function recordApiRequests(page: Page) {
  const requests: { path: string; workspace: string | undefined }[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/v1/")) {
      requests.push({ path: url.pathname, workspace: request.headers()["x-workspace-id"] });
    }
  });
  return requests;
}

test.describe("cold-load workspace header", () => {
  test("AC-9: a signed-in no-workspace user on the user page sends no stale header", async ({
    page,
  }) => {
    const noWorkspaces = { ...IDENTITY, workspaces: [], single_workspace: false };
    await mockApi(page, { signedIn: true, identity: noWorkspaces });
    await seedSelection(page, {
      userId: IDENTITY.id,
      workspaceId: STALE_WORKSPACE,
      identityWorkspaces: [],
    });
    const requests = recordApiRequests(page);

    await page.goto("/project-demo-user");
    await expect(page.getByRole("heading", { name: "Project Demo User Page" })).toBeVisible();

    // /auth/me is the named request the settled identity load sends.
    await expect
      .poll(() => requests.filter((r) => r.path === "/api/v1/auth/me").length)
      .toBeGreaterThanOrEqual(1);
    expect(requests.filter((r) => r.workspace === STALE_WORKSPACE)).toEqual([]);
  });

  test("AC-10 (PC-1): a signed-out visitor on the public page sends no header even when the cached identity lists the stale workspace", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: false });
    await seedSelection(page, {
      userId: OUTGOING_USER,
      workspaceId: STALE_WORKSPACE,
      identityWorkspaces: [
        { id: STALE_WORKSPACE, name: "Outgoing Corp", slug: "outgoing-corp", role: "owner" },
      ],
    });
    const requests = recordApiRequests(page);

    await page.goto("/project-demo-public");
    await expect(page.getByRole("heading", { name: "Project Demo Public Page" })).toBeVisible();

    // The public demo loads /auth/config (useAuthConfig): the named request
    // that proves whether the stale selection reached the wire.
    await expect
      .poll(() => requests.filter((r) => r.path === "/api/v1/auth/config").length)
      .toBeGreaterThanOrEqual(1);
    expect(requests.filter((r) => r.workspace !== undefined)).toEqual([]);
  });

  test("PC-2: a seeded valid selection still sends the workspace header on cold load", async ({
    page,
  }) => {
    await mockApi(page, { signedIn: true });
    await seedSelection(page, {
      userId: IDENTITY.id,
      workspaceId: "ws-1",
      identityWorkspaces: [{ id: "ws-1", name: "Acme Corp", slug: "acme-corp", role: "owner" }],
    });
    const requests = recordApiRequests(page);

    await page.goto("/project-demo-user");
    await expect(page.getByRole("heading", { name: "Project Demo User Page" })).toBeVisible();

    await expect
      .poll(() =>
        requests.some((r) => r.path === "/api/v1/auth/me" && r.workspace === "ws-1"),
      )
      .toBe(true);
  });
});
