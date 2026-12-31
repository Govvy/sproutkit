import type { Page, WebSocketRoute } from "playwright/test";
import { expect } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

const CONVERSATION = {
  id: "conv-1",
  workspace_id: "ws-1",
  title: "Release plan",
  created_by_user_id: "user-1",
  last_message_at: "2026-01-02T10:00:00Z",
  last_message_preview: "before the drop",
  unread_count: 0,
  is_archived: false,
  participants: [],
  created_at: "2026-01-01T09:00:00Z",
  updated_at: "2026-01-02T10:00:00Z",
};

const message = (n: number, body: string) => ({
  id: `msg-${n}`,
  conversation_id: "conv-1",
  sender_type: "user",
  sender_id: "user-2",
  sender_name: "Sam",
  body,
  created_at: `2026-01-02T10:0${n}:00Z`,
});

/** The live gateway: accepts every socket the app opens. */
async function mockGateway(page: Page) {
  const sockets: WebSocketRoute[] = [];
  await page.routeWebSocket(/\/api\/v1\/ws/, (ws) => {
    ws.onMessage((raw) => {
      const frame = JSON.parse(String(raw)) as { type: string };
      if (frame.type !== "auth") return;
      sockets.push(ws);
      ws.send(JSON.stringify({ event: "connected", data: {} }));
    });
  });
  return { sockets, drop: () => sockets[sockets.length - 1].close({ code: 4000 }) };
}

test.describe("live connection", () => {
  test("messages sent while it was down appear once it is back", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    const messages = [message(1, "before the drop")];
    await page.route("**/api/v1/conversations/conv-1/messages**", (route) =>
      route.fulfill({ json: messages }),
    );
    const gateway = await mockGateway(page);

    await page.goto("/inbox");
    await page.getByRole("button", { name: /Release plan/ }).click();
    const pane = page.getByRole("main");
    await expect(pane.getByText("before the drop").last()).toBeVisible();
    await expect.poll(() => gateway.sockets.length).toBeGreaterThan(0);

    const before = gateway.sockets.length;
    messages.push(message(2, "sent during the drop"));
    await gateway.drop();
    await expect.poll(() => gateway.sockets.length).toBeGreaterThan(before);

    await expect(pane.getByText("sent during the drop")).toBeVisible();
  });
});
