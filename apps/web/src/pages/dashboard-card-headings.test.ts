import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const dashboard = readFileSync(new URL("./DashboardPage.tsx", import.meta.url), "utf8");
const noWorkspaceCard = readFileSync(
  new URL("../components/NoWorkspaceCard.tsx", import.meta.url),
  "utf8",
);

/**
 * Every card title written as a heading, as `[level, title]`. Scoped to the
 * `CardHeader` blocks so the page title is not read as a card title.
 */
const headingsIn = (source: string) =>
  [...source.matchAll(/<CardHeader>([\s\S]*?)<\/CardHeader>/g)].flatMap(([, block]) =>
    [...block.matchAll(/<h([1-6])\b[^>]*>([^<]*)</g)].map(([, level, title]) => [level, title]),
  );

/**
 * `CardTitle` renders a div, so the dashboard spells its card titles out as
 * headings. These read the source rather than the DOM: `node --test` cannot
 * render a `.tsx` component here (no jsdom).
 */
test("every dashboard card title is a heading in outline order", () => {
  assert.deepEqual(
    [
      // The card renders h1 on the dashboard (default) and h2 under Profile
      // Settings; only the dashboard branch belongs in this outline.
      ...(dashboard.includes("<NoWorkspaceCard")
        ? headingsIn(noWorkspaceCard).filter(([level]) => level === "1")
        : []),
      ...headingsIn(dashboard),
    ],
    [
      ["1", "No workspace yet"],
      ["2", "Get set up"],
      ["2", "Members"],
      ["2", "Inbox"],
    ],
    "each dashboard card title must be a heading, under the page h1",
  );
});
