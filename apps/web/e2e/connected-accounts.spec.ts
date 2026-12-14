import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * Connected accounts card (#1871): identities endpoints are spec-local mocks
 * registered after `mockApi()` (later handlers win), the authorize hop is
 * answered with a 302 to the callback page, and the token exchange answers
 * the linked outcome. No backend needed.
 */
type IdentityRow = { id: string; provider: string; email: string | null; created_at: string | null };

const GOOGLE = [{ id: "google", display_name: "Google" }];

const ROWS: IdentityRow[] = [
  { id: "id-1", provider: "google", email: "owner@example.com", created_at: "2026-01-02T03:04:05Z" },
  { id: "id-2", provider: "deconfigured-idp", email: null, created_at: "2026-02-03T03:04:05Z" },
];

async function overrideConfig(page: Page, providers: typeof GOOGLE, delayMs = 0) {
  await page.route("**/api/v1/auth/config", async (route) => {
    if (delayMs) await new Promise((resolve) => setTimeout(resolve, delayMs));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        registration_enabled: true,
        password_enabled: true,
        oauth_enabled: providers.length > 0,
        providers,
      }),
    });
  });
}

function mockIdentities(
  page: Page,
  initial: IdentityRow[],
  opts: { listDelayMs?: number; failList?: boolean; deleteStatus?: number; deleteDetail?: string } = {},
) {
  const state = {
    rows: [...initial],
    deleteIds: [] as string[],
    mintHeaders: [] as (string | undefined)[],
    authorizeUrls: [] as string[],
    listCalls: 0,
    allowList: !opts.failList,
  };
  page.route(/\/api\/v1\/auth\/oauth\/identities(?:\/[^?]+)?(?:\?.*)?$/, async (route) => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    const reply = (status: number, body: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (request.method() === "POST" && pathname.endsWith("/identities/link-token")) {
      state.mintHeaders.push(request.headers()["x-requested-with"]);
      return reply(201, { link_token: "ticket-123" });
    }
    if (request.method() === "DELETE") {
      const id = pathname.slice(pathname.lastIndexOf("/") + 1);
      state.deleteIds.push(id);
      if (opts.deleteStatus) return reply(opts.deleteStatus, { detail: opts.deleteDetail ?? "unlink refused" });
      state.rows = state.rows.filter((r) => r.id !== id);
      return route.fulfill({ status: 204, body: "" });
    }
    if (opts.listDelayMs) await new Promise((resolve) => setTimeout(resolve, opts.listDelayMs));
    state.listCalls += 1;
    if (opts.failList && !state.allowList) return reply(500, { detail: "boom" });
    return reply(200, state.rows);
  });
  return state;
}

function mockAuthorize(page: Page, pid: string) {
  page.route(new RegExp(`/api/v1/auth/oauth/${pid}/authorize(?:\\?.*)?$`), async (route) => {
    const url = new URL(route.request().url());
    await route.fulfill({
      status: 302,
      headers: { location: `${url.origin}/oauth/callback?code=linked-code` },
      body: "",
    });
  });
}

const gotoSecurity = (page: Page, suffix = "") => page.goto(`/settings/profile/security${suffix}`);

test.describe("connected accounts card", () => {
  test("lists identities with display name, raw fallback, email fallback and date (AC-1)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, ROWS);
    await gotoSecurity(page);

    await expect(page.getByText("owner@example.com")).toBeVisible();
    await expect(page.getByText("Connected accounts", { exact: true })).toBeVisible();
    await expect(page.getByText("deconfigured-idp")).toBeVisible();
    await expect(page.getByText("No email reported")).toBeVisible();
    await expect(page.getByRole("cell", { name: "Google" })).toBeVisible();
    await expect(page.getByText("2026")).toHaveCount(2);
  });

  test("shows the empty state and keeps link actions (AC-2)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, []);
    await gotoSecurity(page);

    await expect(page.getByText("No connected accounts yet.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Link Google" })).toBeVisible();
  });

  test("shows loading while the list is pending (AC-10)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, ROWS, { listDelayMs: 1500 });
    await gotoSecurity(page);

    await expect(page.getByText("Loading connected accounts…")).toBeVisible();
    await expect(page.getByText("owner@example.com")).toBeVisible();
  });

  test("shows an error with retry, and retry succeeds (AC-10)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    const state = mockIdentities(page, ROWS, { failList: true });
    await gotoSecurity(page);

    await expect(page.getByRole("alert")).toContainText("Could not load connected accounts.");
    state.allowList = true;
    await page.getByRole("button", { name: "Retry" }).click();
    await expect(page.getByText("owner@example.com")).toBeVisible();
  });

  test("offers no link actions when no providers are configured (AC-11)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    mockIdentities(page, ROWS);
    await gotoSecurity(page);

    await expect(page.getByText("owner@example.com")).toBeVisible();
    await expect(page.getByRole("button", { name: /Link / })).toHaveCount(0);
  });

  test("link round trip mints with the CSRF header and lands linked on the profile page (AC-3/AC-4)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    const state = mockIdentities(page, []);
    mockAuthorize(page, "google");
    // Later handler wins over mockApi's exchange: linked outcome, and the
    // identity now exists server-side for the refetched list.
    await page.route("**/api/v1/auth/oauth/token", async (route) => {
      state.rows = [...state.rows, { id: "id-new", provider: "google", email: "linked-owner@example.com", created_at: "2026-03-04T03:04:05Z" }];
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ linked: true, provider: "google" }),
      });
    });
    const authorizeUrls: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/auth/oauth/google/authorize")) authorizeUrls.push(request.url());
    });

    await gotoSecurity(page);
    await page.getByRole("button", { name: "Link Google" }).click();

    await expect(page).toHaveURL(/\/settings\/profile\/security$/);
    await expect(page.getByText("Linked Google successfully.")).toBeVisible();
    await expect(page.getByText("linked-owner@example.com")).toBeVisible();
    await expect(page.getByRole("button", { name: /e2e@example\.com/ })).toBeVisible();
    expect(state.mintHeaders).toEqual(["XMLHttpRequest"]);
    expect(authorizeUrls).toHaveLength(1);
    expect(authorizeUrls[0]).toContain("link=ticket-123");
    await expect(page.getByText("ticket-123")).toHaveCount(0);
  });

  test("defers the linked toast until the config loads, with no raw-id flash (F2/AC-4)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE, 4000);
    mockIdentities(page, []);
    await gotoSecurity(page, "?linked=google");

    // The card and its (empty) list settle while the config is still pending:
    // no toast decision yet, and the param survives for that decision.
    await expect(page.getByText("No connected accounts yet.")).toBeVisible();
    await expect(page.getByText("Linked google successfully.")).toHaveCount(0);
    await expect(page.getByText("Linked Google successfully.")).toHaveCount(0);
    expect(page.url()).toContain("linked=google");

    await expect(page.getByText("Linked Google successfully.")).toBeVisible();
    await expect(page).not.toHaveURL(/linked=/);
  });

  test("already-linked error param shows its message on the profile page and is stripped (AC-5)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, ROWS);
    await gotoSecurity(page, "?error=this%20sign-in%20is%20already%20linked%20to%20another%20account");

    await expect(page.getByText("This sign-in is already linked to another account.")).toBeVisible();
    await expect(page).not.toHaveURL(/error=/);
    await expect(page.getByText("owner@example.com")).toBeVisible();
  });

  test("invalid link token error param shows its message (AC-6)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, []);
    await gotoSecurity(page, "?error=invalid%20or%20expired%20link%20token");

    await expect(page.getByText("This link has expired or was already used. Start linking again.")).toBeVisible();
    await expect(page).not.toHaveURL(/error=/);
  });

  test("cancelling unlink sends no request and keeps the row (AC-7)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    const state = mockIdentities(page, ROWS);
    await gotoSecurity(page);

    await page.getByRole("button", { name: "Unlink" }).first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(state.deleteIds).toEqual([]);
    await expect(page.getByText("owner@example.com")).toBeVisible();
  });

  test("confirmed unlink removes the row after refetch with a success toast (AC-8)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    const state = mockIdentities(page, ROWS);
    await gotoSecurity(page);

    await page.getByRole("button", { name: "Unlink" }).first().click();
    await page.getByRole("dialog").getByRole("button", { name: "Unlink", exact: true }).click();

    await expect(page.getByText("owner@example.com")).toHaveCount(0);
    await expect(page.getByText("Connected account unlinked.")).toBeVisible();
    expect(state.deleteIds).toEqual(["id-1"]);
    await expect(page.getByText("deconfigured-idp")).toBeVisible();
  });

  test("last-method unlink refusal shows the server message and keeps the row (AC-9)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, [ROWS[0]], {
      deleteStatus: 409,
      deleteDetail: "set a password before unlinking your only sign-in method",
    });
    await gotoSecurity(page);

    await page.getByRole("button", { name: "Unlink" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Unlink", exact: true }).click();

    await expect(page.getByText("set a password before unlinking your only sign-in method")).toBeVisible();
    await expect(page.getByText("owner@example.com")).toBeVisible();
  });

  test("other unlink failures show the server message and keep the row (AC-10)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, ROWS, { deleteStatus: 500, deleteDetail: "unlink exploded" });
    await gotoSecurity(page);

    await page.getByRole("button", { name: "Unlink" }).first().click();
    await page.getByRole("dialog").getByRole("button", { name: "Unlink", exact: true }).click();

    await expect(page.getByText("unlink exploded")).toBeVisible();
    await expect(page.getByText("owner@example.com")).toBeVisible();
  });

  test("the member editor shows no connected accounts card (AC-12)", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.route("**/api/v1/users/user-9/profile", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ first_name: "Target", last_name: "Member" }),
      }),
    );
    await page.goto("/users/user-9/settings/security");

    // exact: the settled empty row ("No active sessions.") also contains
    // this substring, so a substring match strict-mode-violates once the
    // sessions query lands — a race the pending window used to hide.
    await expect(page.getByText("Active sessions", { exact: true })).toBeVisible();
    await expect(page.getByText("Connected accounts")).toHaveCount(0);
  });

  test("renders in the pseudo-locale without missing keys (AC-14)", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      identity: { ...IDENTITY, profile: { ...IDENTITY.profile!, locale: "en-XA" } },
    });
    await overrideConfig(page, GOOGLE);
    mockIdentities(page, ROWS);
    await gotoSecurity(page);

    // The card rendered (data rows are not localized) but its English title
    // and fallback text are not what is on screen under en-XA.
    await expect(page.getByText("owner@example.com")).toBeVisible();
    await expect(page.getByText("Connected accounts")).toHaveCount(0);
    await expect(page.getByText("No email reported")).toHaveCount(0);
  });
});
