import assert from "node:assert/strict";
import { test } from "node:test";

import { dispatch } from "./liveDispatch.ts";

function emitted(event: string, data: unknown): unknown[][] {
  const calls: unknown[][] = [];
  dispatch(event, data, (...call) => calls.push(call));
  return calls;
}

test("a project event reaches only its events/ channel, with the raw payload", () => {
  const data = { id: "1", progress: 40 };
  assert.deepEqual(emitted("thing.updated", data), [["events/thing.updated", "updated", data]]);
});

test("a project event named like a template channel does not reach that channel", () => {
  assert.deepEqual(emitted("resources/notifications", null), [
    ["events/resources/notifications", "updated", null],
  ]);
});

test("template events keep their channels", () => {
  const message = { conversation_id: "c1" };
  assert.deepEqual(emitted("notification.created", null), [
    ["resources/notifications", "created", null],
  ]);
  assert.deepEqual(emitted("message.created", message), [
    ["resources/conversations", "updated", message],
    ["resources/conversations/c1/messages", "created", message],
    ["resources/messages", "created", message],
  ]);
  assert.deepEqual(emitted("conversation.renamed", null), [
    ["resources/conversations", "updated", null],
  ]);
});
