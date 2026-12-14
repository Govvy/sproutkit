import assert from "node:assert/strict";
import { test } from "node:test";

import {
  humanizeType,
  mergeVisibleNotificationTypes,
} from "./notification-types.ts";

test("an API-only type renders with its API label and no description", () => {
  assert.deepEqual(
    mergeVisibleNotificationTypes(
      [{ key: "zz_new_thing", label: "ZZ Thing" }],
      [],
      [],
    ),
    [{ key: "zz_new_thing", label: "ZZ Thing" }],
  );
});

test("the API label wins over the web-side title; the description still shows", () => {
  assert.deepEqual(
    mergeVisibleNotificationTypes(
      [{ key: "workspace_invitation", label: "Custom API Label" }],
      [],
      [],
    ),
    [
      {
        key: "workspace_invitation",
        label: "Custom API Label",
        description: "When someone invites you to join a workspace.",
      },
    ],
  );
});

test("conversation_message is excluded from the API list, extraTypes and saved keys", () => {
  const visible = mergeVisibleNotificationTypes(
    [
      { key: "conversation_message", label: "Conversation message" },
      { key: "member_joined", label: "New members" },
    ],
    ["conversation_message"],
    ["conversation_message", "member_removed"],
  );
  assert.deepEqual(
    visible.map((entry) => entry.key),
    ["member_joined", "member_removed"],
  );
});

test("a failed types fetch falls back to extra and saved types", () => {
  assert.deepEqual(
    mergeVisibleNotificationTypes(undefined, ["extra_thing"], [
      "member_joined",
      "unknown_saved_type",
    ]),
    [
      { key: "extra_thing", label: "Extra thing" },
      {
        key: "member_joined",
        label: "New members",
        description: "When someone joins one of your workspaces.",
      },
      { key: "unknown_saved_type", label: "Unknown saved type" },
    ],
  );
  // null is the same fallback signal as undefined.
  assert.deepEqual(mergeVisibleNotificationTypes(null, [], ["member_joined"]), [
    {
      key: "member_joined",
      label: "New members",
      description: "When someone joins one of your workspaces.",
    },
  ]);
});

test("entries are deduped in API, then extra, then saved order", () => {
  const visible = mergeVisibleNotificationTypes(
    [
      { key: "member_joined", label: "API joined label" },
      { key: "workspace_invitation", label: "Workspace invitations" },
      { key: "member_joined", label: "Duplicate ignored" },
    ],
    ["member_joined", "brand_new"],
    ["workspace_invitation", "zz_saved"],
  );
  assert.deepEqual(visible, [
    {
      key: "member_joined",
      label: "API joined label",
      description: "When someone joins one of your workspaces.",
    },
    {
      key: "workspace_invitation",
      label: "Workspace invitations",
      description: "When someone invites you to join a workspace.",
    },
    { key: "brand_new", label: "Brand new" },
    { key: "zz_saved", label: "Zz saved" },
  ]);
});

test("humanizeType keeps its previous behaviour", () => {
  assert.equal(humanizeType("some_new_type"), "Some new type");
  assert.equal(humanizeType("a--b__c"), "A b c");
  assert.equal(humanizeType("_leading_and_trailing_"), "Leading and trailing");
  assert.equal(humanizeType(""), "");
});
