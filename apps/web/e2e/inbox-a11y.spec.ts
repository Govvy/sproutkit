import { expect, type Locator, type Page } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

/**
 * The inbox panes are built from icon-only buttons, so each one has to carry
 * the `title` + `aria-label` pair #332 established in the composer toolbar:
 * `title` paints the hover tooltip, `aria-label` is what a screen reader
 * announces. A control with neither is announced as a bare "button".
 *
 * The accessible name is the invariant and `title` duplicates it, so a control
 * whose two attributes disagree announces one action and hovers another. Align
 * `title` up to the accessible name, never shorten `aria-label` to the tooltip
 * (WCAG 2.5.3, Label in Name). #702: the inbox keeps the native `title` rather
 * than a Radix `Tooltip` (a wrapper span and a portal per button), so the
 * assertion is against the rendered `title` attribute.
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

/** Someone other than the signed-in user, so the avatar opens their profile. */
const PARTICIPANT = {
  type: "user",
  id: "user-2",
  display_name: "Grace Hopper",
  first_name: "Grace",
  last_name: "Hopper",
  email: "grace@example.com",
  avatar_url: null,
};

/** The AppLayout `<main>` — the sidebar's `SidebarInset` `<main>` comes first. */
const pageBody = (page: Page) => page.locator("main").last();

/**
 * Answer `GET /notifications/unread-count` and `GET
 * /conversations/unread-count` with fixed counts.
 *
 * `mockApi` answers them with an empty array, which the component reads as
 * zero unread. A route registered later overrides it, so each count is pinned
 * locally; the pattern is a regex because the call carries a query string,
 * which a glob ending at the resource name would not match. Both are pinned
 * because the badge total is the two summed, so a row with only one of them
 * set still reads a real zero from the other.
 */
async function mockUnreadCounts(page: Page, notifications: number, messages: number) {
  await page.route(/\/api\/v1\/notifications\/unread-count/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ count: notifications }),
    }),
  );
  await page.route(/\/api\/v1\/conversations\/unread-count/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ count: messages }),
    }),
  );
}

/**
 * The bell's accessible name per unread shape. The badge total is unread
 * notifications plus unread conversation messages, so the name splits that
 * total by source: a count asserted as plain "notifications" sends a
 * screen-reader user to a pane that reports none. The names are literals, not a
 * copy of the component's wording, so the count cannot be dropped or
 * misspelled while both sides of the test drift together.
 */
const BELL_NAME_BY_UNREAD = [
  { notifications: 0, messages: 0, unread: 0, name: "Show notifications" },
  { notifications: 1, messages: 0, unread: 1, name: "Show notifications, 1 unread notification" },
  { notifications: 3, messages: 0, unread: 3, name: "Show notifications, 3 unread notifications" },
  {
    notifications: 1,
    messages: 2,
    unread: 3,
    name: "Show notifications, 1 unread notification and 2 unread messages",
  },
];

/**
 * A node line that carries an accessible name: `- button "Search":` for a name
 * computed from aria-label / title / text, or `- combobox: Active` for a Radix
 * trigger named by its value. An unnamed control prints a bare `- button:`.
 */
const NAMED = /^-\s[\w-]+(?:\s+"[^"]+"|:.*\S)/;

/**
 * Every visible button in `scope` carries an accessible name, read from the
 * accessibility snapshot rather than the JSX so a button named by its own text
 * passes without an aria-label; and every icon-only one carries both
 * `title` and `aria-label`, equal to each other. `role="button"` elements count
 * too: the clickable avatars are spans, because they sit inside button rows.
 *
 * The whole audit is retried, from collecting the buttons on, so a pane that is
 * still mounting or re-rendering is read again instead of half before and half
 * after. A mismatch that stays fails with the button it was found on.
 */
async function expectButtonsNamed(scope: Locator) {
  await expect(async () => {
    const buttons = await scope.locator('button:visible, [role="button"]:visible').all();
    let iconOnly = 0;
    for (const button of buttons) {
      const { html, text, title, label } = await button.evaluate(
        (el) => ({
          html: el.outerHTML,
          text: (el as HTMLElement).innerText.trim(),
          title: el.getAttribute("title"),
          label: el.getAttribute("aria-label"),
        }),
        undefined,
        { timeout: 1_000 },
      );
      const node = (await button.ariaSnapshot({ timeout: 1_000 })).split("\n")[0];
      expect(node, `button without an accessible name: ${html}`).toMatch(NAMED);
      if (text !== "") continue;
      iconOnly += 1;
      expect(label, `icon-only button without an aria-label: ${html}`).toMatch(/\S/);
      expect(title, `title and aria-label disagree — align title to the accessible name: ${html}`).toBe(label);
    }
    expect(iconOnly, "no icon-only button rendered — the scope under audit moved").toBeGreaterThan(0);
  }).toPass({ timeout: 10_000 });
}

/**
 * The pane toggle names its own action — "Collapse panel" / "Expand panel" —
 * so its glyph has to follow `leftCollapsed`: a collapsed pane that announces
 * "Expand panel" while painting `PanelLeftClose` shows one action and says
 * another. The collapsed pane is `md:hidden` at the viewport this spec runs at,
 * so the toggle leaves the accessibility tree while staying mounted, and is
 * read with `includeHidden` to reach that state. #897.
 */
async function expectToggleIconTracksName(scope: Locator) {
  const toggle = scope.getByRole("button", { name: /^(Expand|Collapse) panel$/, includeHidden: true });
  await expect(toggle.locator("svg")).toHaveClass(/\blucide-panel-left-close\b/);
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-label", "Expand panel");
  await expect(toggle.locator("svg")).toHaveClass(/\blucide-panel-left-open\b/);
}

test.describe("inbox icon buttons", () => {
  // Below the `md` breakpoint the pane toggles are hidden and drop out of the audit.
  test.use({ viewport: { width: 1280, height: 720 } });

  test("every icon-only button in the list pane is named", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/inbox");
    await expect(page.getByRole("button", { name: "Compose", exact: true })).toBeVisible();

    await expectButtonsNamed(pageBody(page));
  });

  test("every icon-only button in the thread header is named", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [{ ...CONVERSATION, participants: [PARTICIPANT] }] } });
    await page.goto("/inbox");
    await page.getByRole("button", { name: /Release plan/ }).click();
    await expect(page.getByRole("heading", { name: "Release plan" })).toBeVisible();

    // The header is the ancestor of the conversation title that also holds the
    // participants row, so the scope covers the title actions and the
    // recipients action without naming a Tailwind class.
    const header = page.getByRole("heading", { name: "Release plan" }).locator("xpath=../../..");
    await expectButtonsNamed(header);
    await expect(header.getByRole("button", { name: "Edit title", exact: true })).toBeVisible();
    // The avatar's own text is initials, so its action is only in the name.
    await expect(
      header.getByRole("button", { name: "Open profile for Grace H.", exact: true }),
    ).toBeVisible();
  });

  test("every icon-only button in the notifications pane is named", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/inbox");
    // `exact` pins this tab: the header bell opens the same list under the
    // name "Show notifications", which a case-insensitive non-exact query
    // would match too.
    await pageBody(page).getByRole("button", { name: "Notifications", exact: true }).click();

    await expectButtonsNamed(pageBody(page));
  });

  test("the header bell announces its action, not a bare noun", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/inbox");
    // The bell sits in the AppLayout header, outside the panes audited above,
    // so its name is pinned here: a bare noun is announced as a single stray
    // word, the name has to state the action like every other control.
    const bell = page
      .locator("header")
      .getByRole("button", { name: "Show notifications", exact: true });
    await expect(bell).toBeVisible();
    // The name also promises the action, so the click is asserted to open the
    // sheet: a refactor that keeps the string while pointing it at something
    // else leaves the name lying. Assert first, then click — Radix sets
    // `aria-hidden` on the bell while the sheet is open, so a role query for it
    // after the click resolves to nothing.
    await bell.click();
    await expect(page.getByRole("dialog").getByRole("heading", { name: "Notifications" })).toBeVisible();
  });

  // The badge is decoration: the count reaches a screen reader only through
  // the accessible name, so the count is part of the name in the wording of
  // the number it carries. Zero keeps the bare action name pinned above.
  for (const { notifications, messages, unread, name } of BELL_NAME_BY_UNREAD) {
    test(`the bell name reads ${unread} unread from ${notifications} notifications and ${messages} messages`, async ({
      page,
    }) => {
      await mockApi(page, { signedIn: true });
      await mockUnreadCounts(page, notifications, messages);
      await page.goto("/inbox");
      const bell = page.locator("header").getByRole("button", { name, exact: true });
      await expect(bell).toBeVisible();
      // The badge paints the same total the name announces, so a name that
      // keeps its count while the badge loses its digits cannot pass.
      if (unread > 0) await expect(bell).toHaveText(String(unread));
    });
  }

  test("the messages pane toggle paints the icon it announces", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/inbox");
    await expect(page.getByRole("button", { name: "Compose", exact: true })).toBeVisible();

    await expectToggleIconTracksName(pageBody(page));
  });

  test("the notifications pane toggle paints the icon it announces", async ({ page }) => {
    await mockApi(page, { signedIn: true });
    await page.goto("/inbox");
    await pageBody(page).getByRole("button", { name: "Notifications", exact: true }).click();

    await expectToggleIconTracksName(pageBody(page));
  });
});
