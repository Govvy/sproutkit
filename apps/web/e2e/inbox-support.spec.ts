import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

/**
 * Support section in Inbox (#2007): a third `?tab=support` tab segregating
 * direct conversations with currently designated support users. Covers
 * AC-1..AC-17 plus the plan-check folds: F1 accumulated-page reset on
 * archive/unarchive, F2 manual tab switch clearing a mismatched selection,
 * F3 no empty-state flash during the page fill, F5 sidebar highlight.
 */

const participant = (id: string, displayName: string, type = "user") => ({
  id,
  type,
  display_name: displayName,
  first_name: displayName.split(" ")[0],
  last_name: displayName.split(" ").slice(1).join(" ") || null,
  avatar_url: null,
  email: `${id}@example.com`,
});

const viewer = participant("user-1", "E2E User");
const sally = participant("user-support", "Sally Support");
const sam = participant("user-support-2", "Sam Support");
const olga = participant("user-2", "Olga Ordinary");

const SUPPORT_USERS = [
  { id: "user-support", display_name: "Sally Support", avatar_url: null },
  { id: "user-support-2", display_name: "Sam Support", avatar_url: null },
];

const conv = (
  id: string,
  title: string,
  participants: ReturnType<typeof participant>[],
  extra: { unread_count?: number; is_archived?: boolean } = {},
) => ({
  id,
  workspace_id: "ws-1",
  title,
  created_by_user_id: "user-1",
  last_message_at: "2026-01-02T10:00:00Z",
  last_message_preview: `preview ${title}`,
  unread_count: extra.unread_count ?? 0,
  is_archived: extra.is_archived ?? false,
  participants,
  created_at: "2026-01-01T09:00:00Z",
  updated_at: "2026-01-02T10:00:00Z",
});

const supportDM = conv("conv-support", "Support chat", [viewer, sally]);
const ordinaryDM = conv("conv-ordinary", "Ordinary chat", [viewer, olga]);
const groupDM = conv("conv-group", "Group chat", [viewer, sally, olga]);

const rowButton = (page: Page, title: string) =>
  page.getByRole("button", { name: new RegExp(title) });

const supportTab = (page: Page) => page.getByRole("button", { name: "Support", exact: true });

// The archived-filter Radix trigger carries no accessible name (its value is
// not its name), and it is the only combobox in the page body.
const archivedSelect = (page: Page) => page.locator("main").last().getByRole("combobox");

async function mockSupportUsers(
  page: Page,
  getUsers: () => unknown[],
  status = 200,
) {
  await page.route(/\/api\/v1\/members\/support-users/, (route) =>
    route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(
        status === 200 ? getUsers() : { detail: "missing permission: message:create" },
      ),
    }),
  );
}

/** Conversations list with real server archived/q filtering and slicing. */
async function mockConversationsRoute(
  page: Page,
  rows: Array<ReturnType<typeof conv>>,
  opts: { delayMsForLaterPages?: number } = {},
) {
  const starts: number[] = [];
  await page.route(/\/api\/v1\/conversations\?/, async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const parse = (name: string) => {
      const raw = params.get(name);
      if (!raw) return null;
      const dot = raw.indexOf(".");
      return dot >= 0 ? raw.slice(dot + 1) : raw;
    };
    const archived = parse("archived");
    const q = parse("q");
    const filtered = rows.filter((r) => {
      if (archived !== null && r.is_archived !== (archived === "true")) return false;
      if (q && !`${r.title} ${r.last_message_preview}`.toLowerCase().includes(q.toLowerCase()))
        return false;
      return true;
    });
    const start = Number(params.get("_start") ?? 0);
    const end = Number(params.get("_end") ?? filtered.length);
    starts.push(start);
    if (opts.delayMsForLaterPages && start > 0) {
      await new Promise((resolve) => setTimeout(resolve, opts.delayMsForLaterPages));
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: { "x-total-count": String(filtered.length) },
      body: JSON.stringify(filtered.slice(start, end)),
    });
  });
  return { starts };
}

type CreatePayload = {
  title: string | null;
  participant_user_ids: string[];
  initial_message: string;
};

async function mockCreateConversation(
  page: Page,
  payloads: CreatePayload[],
  rows?: Array<ReturnType<typeof conv>>,
) {
  const names: Record<string, string> = {
    "user-support": "Sally Support",
    "user-support-2": "Sam Support",
    "user-2": "Olga Ordinary",
  };
  await page.route(/\/api\/v1\/conversations$/, async (route) => {
    const payload = route.request().postDataJSON() as CreatePayload;
    payloads.push(payload);
    const created = conv(
      "conv-created",
      payload.title ?? "Created support chat",
      [viewer, ...payload.participant_user_ids.map((id) => participant(id, names[id] ?? id))],
    );
    rows?.push(created);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(created),
    });
  });
}

async function forbidMembersList(page: Page) {
  const attempts = { count: 0 };
  await page.route(/\/api\/v1\/members\?/, async (route) => {
    attempts.count += 1;
    await route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({ detail: "missing permission: member:read" }),
    });
  });
  return attempts;
}

async function fillDialogEditor(page: Page, text: string) {
  const dialog = page.getByRole("dialog", { name: "New conversation" });
  const editor = dialog.locator('[contenteditable="true"]');
  await editor.click();
  await page.keyboard.type(text);
}

const identityWithPermissions = (permissions: string[]) => ({
  ...IDENTITY,
  is_superuser: false,
  permissions,
  workspaces: [{ ...IDENTITY.workspaces[0], role: "member", permissions }],
});

test.describe("support section in inbox", () => {
  test("AC-1 tab sits between Messages and Notifications and survives reload", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [ordinaryDM], "members/support-users": [] },
    });
    await page.goto("/inbox");

    const messages = page.getByRole("button", { name: "Messages", exact: true });
    const notifications = page.getByRole("button", { name: "Notifications", exact: true });
    await expect(supportTab(page)).toBeVisible();
    const boxes = await Promise.all(
      [messages, supportTab(page), notifications].map((b) => b.boundingBox()),
    );
    expect(boxes[0]!.x).toBeLessThan(boxes[1]!.x);
    expect(boxes[1]!.x).toBeLessThan(boxes[2]!.x);

    await supportTab(page).click();
    await expect.poll(() => page.url()).toContain("tab=support");
    await expect(page.getByText("No support users are available yet.")).toBeVisible();

    await page.reload();
    await expect(page.getByText("No support users are available yet.")).toBeVisible();
    await expect.poll(() => page.url()).toContain("tab=support");
  });

  test("AC-2/F5 sidebar Support opens ?tab=support and highlights only there", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { "members/support-users": [] } });
    await page.goto("/inbox");

    const sidebarSupport = page.getByRole("link", { name: "Support", exact: true });
    await expect(sidebarSupport).toBeVisible();
    await expect(sidebarSupport).toHaveAttribute("data-active", "false");

    await sidebarSupport.click();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/inbox");
    await expect.poll(() => page.url()).toContain("tab=support");
    await expect(page.getByText("No support users are available yet.")).toBeVisible();
    await expect(sidebarSupport).toHaveAttribute("data-active", "true");
  });

  test("R2 exactly one sidebar entry is active on /inbox, ?tab=support and ?tab=notifications (N1)", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { "members/support-users": [] } });
    const nav = page.getByRole("navigation", { name: "Main" });
    const sidebarInbox = nav.getByRole("link", { name: /Inbox/ });
    const sidebarSupport = page.getByRole("link", { name: "Support", exact: true });

    await page.goto("/inbox");
    await expect(sidebarInbox).toHaveAttribute("data-active", "true");
    await expect(sidebarSupport).toHaveAttribute("data-active", "false");
    await expect(nav.locator('[data-active="true"]')).toHaveCount(1);

    await page.goto("/inbox?tab=support");
    await expect(sidebarSupport).toHaveAttribute("data-active", "true");
    await expect(sidebarInbox).toHaveAttribute("data-active", "false");
    await expect(nav.locator('[data-active="true"]')).toHaveCount(1);

    await page.goto("/inbox?tab=notifications");
    await expect(sidebarInbox).toHaveAttribute("data-active", "true");
    await expect(sidebarSupport).toHaveAttribute("data-active", "false");
    await expect(nav.locator('[data-active="true"]')).toHaveCount(1);
  });

  test("AC-6/AC-7 designated DM is in Support only; ordinary DM in Messages only", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [supportDM, ordinaryDM], "members/support-users": [SUPPORT_USERS[0]] },
    });
    await page.goto("/inbox");
    await expect(rowButton(page, "Ordinary chat")).toBeVisible();
    await expect(rowButton(page, "Support chat")).toHaveCount(0);

    await supportTab(page).click();
    await expect(rowButton(page, "Support chat")).toBeVisible();
    await expect(rowButton(page, "Ordinary chat")).toHaveCount(0);
  });

  test("AC-7 group with a designated participant stays in Messages", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [groupDM], "members/support-users": [SUPPORT_USERS[0]] },
    });
    await page.goto("/inbox");
    await expect(rowButton(page, "Group chat")).toBeVisible();
    await supportTab(page).click();
    await expect(rowButton(page, "Group chat")).toHaveCount(0);
    await expect(page.getByText("No support conversations yet.")).toBeVisible();
  });

  test("AC-7 designated viewer's DM with an ordinary member stays in Messages", async ({ page }) => {
    const designatedViewerDM = conv("conv-viewer-desig", "Viewer designated chat", [viewer, olga]);
    await mockApi(page, {
      signedIn: true,
      lists: {
        conversations: [designatedViewerDM],
        "members/support-users": [
          { id: "user-1", display_name: "E2E User", avatar_url: null },
          SUPPORT_USERS[0],
        ],
      },
    });
    await page.goto("/inbox");
    await expect(rowButton(page, "Viewer designated chat")).toBeVisible();
    await supportTab(page).click();
    await expect(rowButton(page, "Viewer designated chat")).toHaveCount(0);
  });

  test("AC-8 a designated DM created via Messages compose lands in Support", async ({ page }) => {
    const payloads: CreatePayload[] = [];
    await mockApi(page, {
      signedIn: true,
      lists: {
        members: [
          { ...sally, membership_id: "mem-s", role_id: "2", role: "member", status: "active" },
          { ...olga, membership_id: "mem-o", role_id: "2", role: "member", status: "active" },
        ],
        "members/support-users": SUPPORT_USERS,
      },
    });
    const createdRows: Array<ReturnType<typeof conv>> = [];
    await mockConversationsRoute(page, createdRows);
    await mockCreateConversation(page, payloads, createdRows);

    await page.goto("/inbox");
    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await dialog.getByRole("combobox").click();
    // The members-mode option renders the shortened display name ("Sally S.").
    await page.getByRole("option", { name: /user-support@example\.com/ }).click();
    await fillDialogEditor(page, "hello via messages compose");
    await dialog.getByRole("button", { name: "Create", exact: true }).click();

    await expect(page.getByRole("heading", { name: "Created support chat" })).toBeVisible();
    await expect.poll(() => page.url()).toContain("tab=support");
    expect(payloads).toHaveLength(1);
    expect(payloads[0]!.participant_user_ids).toEqual(["user-support"]);

    await page.getByRole("button", { name: "Messages", exact: true }).click();
    await expect(rowButton(page, "Created support chat")).toHaveCount(0);
  });

  test("AC-3 support conversation thread reads and sends like Messages", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [supportDM], "members/support-users": [SUPPORT_USERS[0]] },
    });
    const sent: Array<{ body: string }> = [];
    await page.route(/\/api\/v1\/conversations\/conv-support\/messages\?/, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "msg-1",
            conversation_id: "conv-support",
            sender_type: "user",
            sender_id: "user-support",
            sender_name: "Sally Support",
            body: "How can I help?",
            created_at: "2026-01-02T10:00:00Z",
          },
        ]),
      }),
    );
    await page.route(/\/api\/v1\/conversations\/conv-support\/messages$/, async (route) => {
      const body = route.request().postDataJSON() as { body: string };
      sent.push(body);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "msg-2",
          conversation_id: "conv-support",
          sender_type: "user",
          sender_id: "user-1",
          sender_name: "E2E User",
          body: body.body,
          created_at: "2026-01-02T11:00:00Z",
        }),
      });
    });

    await page.goto("/inbox?tab=support");
    await rowButton(page, "Support chat").click();
    await expect(page.getByRole("heading", { name: "Support chat" })).toBeVisible();
    await expect(page.getByText("How can I help?")).toBeVisible();

    const editor = page.locator("main").last().locator('[contenteditable="true"]');
    await editor.click();
    await page.keyboard.type("Thanks, here is my answer");
    await page.getByRole("button", { name: "Send", exact: true }).click();

    await expect(page.getByTestId("thread-messages").getByText("Thanks, here is my answer")).toBeVisible();
    expect(sent).toEqual([{ body: "Thanks, here is my answer", mentioned_user_ids: [] }]);
  });

  test("AC-4 unread marks, tab has no badge, sidebar total unchanged", async ({ page }) => {
    const unreadSupport = conv("conv-support", "Support chat", [viewer, sally], { unread_count: 2 });
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [unreadSupport], "members/support-users": [SUPPORT_USERS[0]] },
    });
    await page.route(/\/api\/v1\/conversations\/unread-count/, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ count: 3 }),
      }),
    );
    let reads = 0;
    await page.route(/\/api\/v1\/conversations\/conv-support\/read$/, async (route) => {
      reads += 1;
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });

    await page.goto("/inbox?tab=support");
    const row = rowButton(page, "Support chat");
    await expect(row.getByText("2", { exact: true })).toBeVisible();
    await expect(supportTab(page)).toHaveText("Support");
    await expect(
      page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: /Inbox/ }),
    ).toContainText("3");

    await row.click();
    await expect(page.getByRole("heading", { name: "Support chat" })).toBeVisible();
    await expect.poll(() => reads).toBeGreaterThan(0);
    await expect(row.getByText("2", { exact: true })).toHaveCount(0);
  });

  test("AC-5 search and archived filter restrict Support, newest first", async ({ page }) => {
    const rows = [
      conv("conv-s-new", "Support newer", [viewer, sally]),
      conv("conv-s-old", "Support older", [viewer, sam]),
      conv("conv-s-arch", "Support archived chat", [viewer, sally], { is_archived: true }),
      ordinaryDM,
    ];
    await mockApi(page, { signedIn: true });
    await mockSupportUsers(page, () => [SUPPORT_USERS[0], SUPPORT_USERS[1]]);
    await mockConversationsRoute(page, rows);

    await page.goto("/inbox?tab=support");
    await expect(rowButton(page, "Support newer")).toBeVisible();
    await expect(rowButton(page, "Support archived chat")).toHaveCount(0);
    const newerBox = await rowButton(page, "Support newer").boundingBox();
    const olderBox = await rowButton(page, "Support older").boundingBox();
    expect(newerBox!.y).toBeLessThan(olderBox!.y);

    await page.getByRole("button", { name: "Search", exact: true }).click();
    await page.getByPlaceholder("Search title or preview…").fill("Support archived chat");
    await expect(page.getByText("No support conversations yet.")).toBeVisible();
    await page.getByRole("button", { name: "Clear search", exact: true }).click();
    await expect(rowButton(page, "Support newer")).toBeVisible();

    await page.keyboard.press("Escape");
    await archivedSelect(page).click();
    await page.getByRole("option", { name: "Archived", exact: true }).click();
    await expect(rowButton(page, "Support archived chat")).toBeVisible();
    await expect(rowButton(page, "Support newer")).toHaveCount(0);
  });

  test("AC-9 fill reaches beyond page 1 for both sections", async ({ page }) => {
    const ordinaryRows = Array.from({ length: 40 }, (_, i) =>
      conv(`conv-o-${i + 1}`, `Ordinary ${String(i + 1).padStart(2, "0")}`, [viewer, olga]),
    );
    const supportRows = Array.from({ length: 5 }, (_, i) =>
      conv(`conv-s-${i + 1}`, `SupportEx ${String(i + 1).padStart(2, "0")}`, [viewer, sally]),
    );
    await mockApi(page, {
      signedIn: true,
      lists: {
        conversations: [...ordinaryRows, ...supportRows],
        "members/support-users": [SUPPORT_USERS[0]],
      },
    });

    await page.goto("/inbox?tab=support");
    await expect(page.getByRole("button", { name: /SupportEx/ })).toHaveCount(5);

    await page.getByRole("button", { name: "Messages", exact: true }).click();
    await expect(page.getByRole("button", { name: /Ordinary \d+/ })).toHaveCount(20);
  });

  test("F1 archive/unarchive of a page-2 support row takes effect without reload", async ({ page }) => {
    const target = conv("conv-target", "Support page2 target", [viewer, sally]);
    const rows: Array<ReturnType<typeof conv>> = [
      ...Array.from({ length: 20 }, (_, i) =>
        conv(`conv-o-${i + 1}`, `Filler ordinary ${i + 1}`, [viewer, olga]),
      ),
      target,
      ...Array.from({ length: 4 }, (_, i) =>
        conv(`conv-o2-${i + 1}`, `Tail ordinary ${i + 1}`, [viewer, olga]),
      ),
    ];
    await mockApi(page, { signedIn: true });
    await mockSupportUsers(page, () => [SUPPORT_USERS[0]]);
    await mockConversationsRoute(page, rows);
    await page.route(/\/api\/v1\/conversations\/([^/]+)\/archive$/, async (route) => {
      const id = /\/conversations\/([^/]+)\/archive$/.exec(new URL(route.request().url()).pathname)![1];
      const body = route.request().postDataJSON() as { archived: boolean };
      const found = rows.find((r) => r.id === id);
      if (found) found.is_archived = body.archived;
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });

    await page.goto("/inbox?tab=support");
    const targetButton = rowButton(page, "Support page2 target");
    await expect(targetButton).toBeVisible();

    const rowScope = targetButton.locator("xpath=ancestor::div[contains(@class,'group')]");

    await rowScope.getByRole("button", { name: "Archive", exact: true }).click();
    await rowScope.getByRole("button", { name: "Confirm archive", exact: true }).click();
    await expect(targetButton).toHaveCount(0);

    await archivedSelect(page).click();
    await page.getByRole("option", { name: "Archived", exact: true }).click();
    await expect(targetButton).toBeVisible();

    const archivedScope = targetButton.locator("xpath=ancestor::div[contains(@class,'group')]");
    await archivedScope.getByRole("button", { name: "Unarchive", exact: true }).click();
    await archivedScope.getByRole("button", { name: "Confirm unarchive", exact: true }).click();
    await expect(targetButton).toHaveCount(0);
  });

  test("R1 opening a page-2-slice row clears unread without reload; live message updates it", async ({ page }) => {
    const target = conv("conv-target", "Support page2 target", [viewer, sally], { unread_count: 2 });
    const rows: Array<ReturnType<typeof conv>> = [
      ...Array.from({ length: 20 }, (_, i) =>
        conv(`conv-f1-${i + 1}`, `Filler one ${i + 1}`, [viewer, olga]),
      ),
      target,
      ...Array.from({ length: 19 }, (_, i) =>
        conv(`conv-f2-${i + 1}`, `Filler two ${i + 1}`, [viewer, olga]),
      ),
      ...Array.from({ length: 5 }, (_, i) =>
        conv(`conv-f3-${i + 1}`, `Filler three ${i + 1}`, [viewer, olga]),
      ),
    ];
    await mockApi(page, { signedIn: true });
    await mockSupportUsers(page, () => [SUPPORT_USERS[0]]);
    const { starts } = await mockConversationsRoute(page, rows);
    await page.route(/\/api\/v1\/conversations\/conv-target\/messages\?/, (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: "[]" }),
    );
    let reads = 0;
    await page.route(/\/api\/v1\/conversations\/conv-target\/read$/, async (route) => {
      reads += 1;
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });
    let sendLive: ((bodyPreview: string) => void) | undefined;
    await page.routeWebSocket(/.*\/api\/v1\/ws.*/, (ws) => {
      sendLive = (bodyPreview: string) =>
        ws.send(
          JSON.stringify({
            event: "message.created",
            data: {
              workspace_id: "ws-1",
              conversation_id: "conv-target",
              message_id: "msg-live-r1",
              sender_id: "user-support",
              sender_type: "user",
              sender_name: "Sally Support",
              body: bodyPreview,
              body_preview: bodyPreview,
              created_at: "2026-01-03T10:00:00Z",
            },
          }),
        );
      ws.onMessage(() => {});
    });

    await page.goto("/inbox?tab=support");
    const targetButton = rowButton(page, "Support page2 target");
    await expect(targetButton).toBeVisible();
    // The scan must be past the target's slice (page 3 in flight) so the
    // active page differs from the slice holding the target row.
    await expect.poll(() => starts).toContain(40);
    await expect(targetButton.getByText("2", { exact: true })).toBeVisible();

    await targetButton.click();
    await expect(page.getByRole("heading", { name: "Support page2 target" })).toBeVisible();
    await expect.poll(() => reads).toBeGreaterThan(0);
    await expect(targetButton.getByText("2", { exact: true })).toHaveCount(0);

    await expect.poll(() => sendLive).toBeDefined();
    sendLive!("live preview from Sally");
    await expect(targetButton.getByText("live preview from Sally")).toBeVisible();
    await expect(targetButton.getByText("1", { exact: true })).toBeVisible();
  });

  test("AC-10 designation flips move the DM between sections on reload", async ({ page }) => {
    let designated: unknown[] = [SUPPORT_USERS[0]];
    await mockApi(page, { signedIn: true, lists: { conversations: [supportDM] } });
    await mockSupportUsers(page, () => designated);

    await page.goto("/inbox?tab=support");
    await expect(rowButton(page, "Support chat")).toBeVisible();

    designated = [];
    await page.reload();
    await expect(page.getByText("No support users are available yet.")).toBeVisible();
    await page.getByRole("button", { name: "Messages", exact: true }).click();
    await expect(rowButton(page, "Support chat")).toBeVisible();
    await rowButton(page, "Support chat").click();
    await expect(page.getByRole("heading", { name: "Support chat" })).toBeVisible();

    designated = [SUPPORT_USERS[0]];
    await page.reload();
    await supportTab(page).click();
    await expect(rowButton(page, "Support chat")).toBeVisible();
  });

  test("AC-11 support compose offers only designated users, exactly one recipient", async ({ page }) => {
    const payloads: CreatePayload[] = [];
    await mockApi(page, {
      signedIn: true,
      lists: {
        members: [
          { ...olga, membership_id: "mem-o", role_id: "2", role: "member", status: "active" },
        ],
      },
    });
    await mockSupportUsers(page, () => SUPPORT_USERS);
    const memberAttempts = await forbidMembersList(page);
    const createdRows: Array<ReturnType<typeof conv>> = [];
    await mockConversationsRoute(page, createdRows);
    await mockCreateConversation(page, payloads, createdRows);

    await page.goto("/inbox?tab=support");
    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await expect(dialog.getByText("Start a conversation with a support user. Markdown supported.")).toBeVisible();
    await expect(dialog.getByText("Select exactly one support user.")).toBeVisible();

    await dialog.getByRole("combobox").click();
    await expect(page.getByRole("option", { name: /Sally Support/ })).toBeAttached();
    await expect(page.getByRole("option", { name: /Olga Ordinary/ })).toHaveCount(0);
    await expect(page.getByText(/Olga Ordinary/)).toHaveCount(0);
    expect(memberAttempts.count).toBe(0);

    await page.getByRole("option", { name: /Sally Support/ }).click();
    await page.getByRole("option", { name: /Sam Support/ }).click();
    await expect(dialog.getByRole("combobox")).toContainText("Sam Support");
    await expect(dialog.getByRole("combobox")).not.toContainText("Sally Support");

    // Empty body blocks submission.
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(dialog.getByText("Message is required")).toBeVisible();
    expect(payloads).toHaveLength(0);

    await fillDialogEditor(page, "support please");
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Created support chat" })).toBeVisible();
    await expect.poll(() => page.url()).toContain("tab=support");
    expect(payloads).toEqual([
      { title: null, participant_user_ids: ["user-support-2"], initial_message: "support please" },
    ]);
  });

  test("AC-12 message:create without member:read creates from Support compose silently", async ({ page }) => {
    const payloads: CreatePayload[] = [];
    await mockApi(page, {
      signedIn: true,
      identity: identityWithPermissions(["message:read", "message:create", "message:update"]),
      lists: { conversations: [] },
    });
    await mockSupportUsers(page, () => [SUPPORT_USERS[0]]);
    const memberAttempts = await forbidMembersList(page);
    const createdRows: Array<ReturnType<typeof conv>> = [];
    await mockConversationsRoute(page, createdRows);
    await mockCreateConversation(page, payloads, createdRows);

    await page.goto("/inbox?tab=support");
    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await dialog.getByRole("combobox").click();
    await page.getByRole("option", { name: /Sally Support/ }).click();
    expect(memberAttempts.count).toBe(0);

    await fillDialogEditor(page, "help without member read");
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Created support chat" })).toBeVisible();
    expect(payloads[0]!.participant_user_ids).toEqual(["user-support"]);

    // The landed thread's mention fetch hits the 403 member list; it stays silent.
    await expect.poll(() => memberAttempts.count).toBeGreaterThan(0);
    await page.waitForTimeout(1_200);
    await expect(page.locator('[data-sonner-toast][data-type="error"]')).toHaveCount(0);
    await expect(page.getByText("missing permission: member:read")).toHaveCount(0);
  });

  test("AC-13 no designated users: empty state, compose offers nobody, no error", async ({ page }) => {
    const payloads: CreatePayload[] = [];
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [ordinaryDM], "members/support-users": [] },
    });
    await mockCreateConversation(page, payloads);

    await page.goto("/inbox?tab=support");
    await expect(page.getByText("No support users are available yet.")).toBeVisible();

    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await dialog.getByRole("combobox").click();
    await expect(page.getByText("No support users available.")).toBeAttached();
    await expect(page.getByRole("option")).toHaveCount(0);

    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    await expect(dialog).toBeVisible();
    expect(payloads).toHaveLength(0);
    await expect(page.locator('[data-sonner-toast][data-type="error"]')).toHaveCount(0);
    await expect(page.getByText(/missing permission/)).toHaveCount(0);
  });

  test("AC-14 designated users but no support conversations: empty list, compose still offers them", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [ordinaryDM], "members/support-users": [SUPPORT_USERS[0]] },
    });

    await page.goto("/inbox?tab=support");
    await expect(page.getByText("No support conversations yet.")).toBeVisible();

    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await dialog.getByRole("combobox").click();
    await expect(page.getByRole("option", { name: /Sally Support/ })).toBeAttached();
    await dialog.getByRole("button", { name: "Cancel", exact: true }).click();

    await archivedSelect(page).click();
    await page.getByRole("option", { name: "Archived", exact: true }).click();
    await expect(page.getByText("No archived support conversations.")).toBeVisible();
  });

  test("AC-15 deep links classify beyond page 1; unknown id keeps no-selection", async ({ page }) => {
    const fillers = Array.from({ length: 20 }, (_, i) =>
      conv(`conv-f-${i + 1}`, `Filler ${i + 1}`, [viewer, olga]),
    );
    const namedSupport = conv("conv-named-support", "Named support chat", [viewer, sally]);
    const namedOrdinary = conv("conv-named-ordinary", "Named ordinary chat", [viewer, olga]);
    await mockApi(page, {
      signedIn: true,
      lists: {
        conversations: [...fillers, namedSupport, namedOrdinary],
        "members/support-users": [SUPPORT_USERS[0]],
      },
    });

    await page.goto("/inbox?tab=messages&conversationId=conv-named-support");
    await expect(page.getByRole("heading", { name: "Named support chat" })).toBeVisible();
    await expect.poll(() => page.url()).toContain("tab=support");

    await page.goto("/inbox?tab=support&conversationId=conv-named-ordinary");
    await expect(page.getByRole("heading", { name: "Named ordinary chat" })).toBeVisible();
    await expect.poll(() => page.url()).toContain("tab=messages");

    await page.goto("/inbox?tab=messages&conversationId=missing-id");
    await expect(page.getByText("Select a conversation to read")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Named support chat" })).toHaveCount(0);
  });

  test("AC-16 without message:create: Support tab, no-users state, all in Messages", async ({ page }) => {
    const payloads: CreatePayload[] = [];
    await mockApi(page, {
      signedIn: true,
      identity: identityWithPermissions(["message:read", "message:update"]),
      lists: { conversations: [supportDM] },
    });
    await mockSupportUsers(page, () => [], 403);
    await mockCreateConversation(page, payloads);

    await page.goto("/inbox");
    await expect(rowButton(page, "Support chat")).toBeVisible();
    await expect(supportTab(page)).toBeVisible();

    await supportTab(page).click();
    await expect(page.getByText("No support users are available yet.")).toBeVisible();
    await expect(rowButton(page, "Support chat")).toHaveCount(0);

    await page.getByRole("button", { name: "Compose", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New conversation" });
    await dialog.getByRole("combobox").click();
    await expect(page.getByText("No support users available.")).toBeAttached();
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    expect(payloads).toHaveLength(0);
    await dialog.getByRole("button", { name: "Cancel", exact: true }).click();

    await page.waitForTimeout(1_200);
    await expect(page.locator('[data-sonner-toast][data-type="error"]')).toHaveCount(0);
  });

  test("AC-17 support texts render from the en catalog", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [], "members/support-users": [] },
    });
    await page.goto("/inbox?tab=support");
    await expect(supportTab(page)).toHaveText("Support");
    await expect(page.getByText("No support users are available yet.")).toBeVisible();
    // Missing-key failures are enforced by e2e/fixtures.ts in every test.
  });

  test("F2 manual tab switch closes a mismatched thread; deep link still lands classified", async ({ page }) => {
    await mockApi(page, {
      signedIn: true,
      lists: { conversations: [supportDM, ordinaryDM], "members/support-users": [SUPPORT_USERS[0]] },
    });

    await page.goto("/inbox?tab=support");
    await rowButton(page, "Support chat").click();
    await expect(page.getByRole("heading", { name: "Support chat" })).toBeVisible();

    await page.getByRole("button", { name: "Messages", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Support chat" })).toHaveCount(0);
    await expect(page.getByText("Select a conversation to read")).toBeVisible();
    await expect.poll(() => page.url()).not.toContain("conversationId=conv-support");

    await page.goto("/inbox?tab=messages&conversationId=conv-support");
    await expect(page.getByRole("heading", { name: "Support chat" })).toBeVisible();
    await expect.poll(() => page.url()).toContain("tab=support");
  });

  test("F3 no empty state flashes while the fill is still fetching later pages", async ({ page }) => {
    const rows = Array.from({ length: 25 }, (_, i) =>
      conv(`conv-o-${i + 1}`, `Ordinary ${i + 1}`, [viewer, olga]),
    );
    await mockApi(page, { signedIn: true });
    await mockSupportUsers(page, () => [SUPPORT_USERS[0]]);
    const { starts } = await mockConversationsRoute(page, rows, { delayMsForLaterPages: 2_500 });

    await page.goto("/inbox?tab=support");
    // Page 2 is in flight (delayed); the scan is not exhausted yet.
    await expect.poll(() => starts).toContain(20);
    await expect(page.getByText("No support conversations yet.")).toHaveCount(0);
    await expect(page.getByText("No support users are available yet.")).toHaveCount(0);

    await expect(page.getByText("No support conversations yet.")).toBeVisible();
  });
});
