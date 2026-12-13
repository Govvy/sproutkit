import assert from "node:assert/strict";
import { test } from "node:test";

import {
  classifyConversation,
  isSupportConversation,
  patchConversationInSlices,
  partitionConversations,
  shouldFetchNextPage,
} from "./support-conversation.ts";

const VIEWER = "user-1";
const SUPPORT = "user-support";
const SUPPORT_2 = "user-support-2";
const ORDINARY = "user-2";
const designated = new Set([SUPPORT, SUPPORT_2]);

const participant = (id: string, type = "user") => ({ id, type });
const dm = (otherId: string, otherType = "user") => [participant(VIEWER), participant(otherId, otherType)];
const conv = (id: string, participants: Array<{ id: string; type?: string }>) => ({ id, participants });

test("a designated DM is support for both designated viewers", () => {
  assert.equal(isSupportConversation(dm(SUPPORT), VIEWER, designated), true);
  assert.equal(
    isSupportConversation([participant(SUPPORT), participant(SUPPORT_2)], SUPPORT, designated),
    true,
  );
});

test("ordinary, group, agent, viewer-absent and empty conversations are ordinary", () => {
  assert.equal(isSupportConversation(dm(ORDINARY), VIEWER, designated), false);
  assert.equal(
    isSupportConversation([participant(VIEWER), participant(SUPPORT), participant(ORDINARY)], VIEWER, designated),
    false,
  );
  assert.equal(isSupportConversation(dm(SUPPORT, "agent"), VIEWER, designated), false);
  assert.equal(isSupportConversation(dm(SUPPORT), "user-9", designated), false);
  assert.equal(isSupportConversation([], VIEWER, designated), false);
  assert.equal(isSupportConversation(null, VIEWER, designated), false);
  assert.equal(isSupportConversation(undefined, VIEWER, designated), false);
  assert.equal(isSupportConversation(dm(SUPPORT), null, designated), false);
  assert.equal(isSupportConversation(dm(SUPPORT), undefined, designated), false);
});

test("the viewer's own designation does not make their ordinary DMs support", () => {
  assert.equal(isSupportConversation(dm(ORDINARY), SUPPORT, designated), false);
  assert.equal(isSupportConversation(dm(SUPPORT), SUPPORT, designated), false);
});

test("partition preserves server order and separates both sections", () => {
  const rows = [
    conv("o1", dm(ORDINARY)),
    conv("s1", dm(SUPPORT)),
    conv("g1", [participant(VIEWER), participant(SUPPORT), participant(ORDINARY)]),
    conv("s2", dm(SUPPORT_2)),
    conv("o2", dm("user-3")),
  ];
  const { support, ordinary } = partitionConversations(rows, VIEWER, designated);
  assert.deepEqual(support.map((c) => c.id), ["s1", "s2"]);
  assert.deepEqual(ordinary.map((c) => c.id), ["o1", "g1", "o2"]);
});

test("fill continues below 20 across many pages and stops at the server total", () => {
  // No fixed cap: still fetching after more than three pages while short.
  assert.equal(shouldFetchNextPage({ sectionMatches: 0, fetchedCount: 61, total: 100 }), true);
  assert.equal(shouldFetchNextPage({ sectionMatches: 19, fetchedCount: 99, total: 100 }), true);
  assert.equal(shouldFetchNextPage({ sectionMatches: 19, fetchedCount: 100, total: 100 }), false);
  assert.equal(shouldFetchNextPage({ sectionMatches: 20, fetchedCount: 40, total: 100 }), false);
  assert.equal(shouldFetchNextPage({ sectionMatches: 25, fetchedCount: 40, total: 100 }), false);
  assert.equal(shouldFetchNextPage({ sectionMatches: 0, fetchedCount: 0, total: 0 }), false);
});

test("matches accumulate across fake pages to a 20-row section slice", () => {
  const pages = Array.from({ length: 5 }, (_, page) =>
    Array.from({ length: 20 }, (_, i) => {
      const n = page * 20 + i;
      const isSupportRow = n % 4 === 0;
      return conv(`c${n}`, dm(isSupportRow ? SUPPORT : ORDINARY));
    }),
  );
  const flat = pages.flat();
  const { support, ordinary } = partitionConversations(flat, VIEWER, designated);
  assert.equal(support.length, 25);
  assert.equal(ordinary.length, 75);
  assert.deepEqual(
    support.slice(0, 20).map((c) => c.id),
    Array.from({ length: 20 }, (_, i) => `c${i * 4}`),
  );
});

test("a pending named conversation keeps fetching past 20 matches until found or exhausted", () => {
  assert.equal(
    shouldFetchNextPage({ sectionMatches: 20, fetchedCount: 60, total: 100, namedPending: true, namedFound: false }),
    true,
  );
  assert.equal(
    shouldFetchNextPage({ sectionMatches: 20, fetchedCount: 100, total: 100, namedPending: true, namedFound: false }),
    false,
  );
  // Once found, the pending scan ends and the normal section fill decides.
  assert.equal(
    shouldFetchNextPage({ sectionMatches: 20, fetchedCount: 20, total: 100, namedPending: true, namedFound: true }),
    false,
  );
  assert.equal(
    shouldFetchNextPage({ sectionMatches: 0, fetchedCount: 20, total: 100, namedPending: true, namedFound: true }),
    true,
  );
});

test("a patched conversation mirrors into the earlier slice holding it (R1)", () => {
  const row = (id: string, at: string, unread: number) => ({
    ...conv(id, dm(ORDINARY)),
    last_message_at: at,
    last_message_preview: `preview ${id}`,
    unread_count: unread,
  });
  const page1 = [row("a", "2026-01-03T10:00:00Z", 0)];
  const page2 = [row("b", "2026-01-02T10:00:00Z", 2), row("c", "2026-01-01T10:00:00Z", 0)];
  const slices = { 1: page1, 2: page2 };

  // Mark-read patch: unread clears on the page-2 slice, page 1 untouched.
  const read = patchConversationInSlices(slices, { ...page2[0]!, unread_count: 0 });
  assert.notEqual(read, slices);
  assert.equal(read[1], page1);
  assert.equal(read[2]![0]!.unread_count, 0);

  // Live-message patch shape: preview/timestamp bump re-sorts within the slice.
  const bumped = patchConversationInSlices(slices, {
    ...page2[1]!,
    last_message_at: "2026-01-04T10:00:00Z",
    last_message_preview: "fresh preview",
    unread_count: 1,
  });
  assert.deepEqual(bumped[2]!.map((r) => r.id), ["c", "b"]);
  assert.equal(bumped[2]![0]!.last_message_preview, "fresh preview");
  assert.equal(bumped[2]![0]!.unread_count, 1);

  // Unknown id and already-identical row keep the same reference.
  assert.equal(patchConversationInSlices(slices, row("missing", "2026-01-05T10:00:00Z", 1)), slices);
  assert.equal(patchConversationInSlices(slices, page2[0]!), slices);
});

test("a named conversation on a later page returns its classification; exhaustion returns none", () => {
  const rows = [
    ...Array.from({ length: 40 }, (_, i) => conv(`o${i}`, dm(ORDINARY))),
    conv("named-support", dm(SUPPORT)),
    conv("named-ordinary", dm(ORDINARY)),
  ];
  assert.equal(classifyConversation(rows, "named-support", VIEWER, designated), "support");
  assert.equal(classifyConversation(rows, "named-ordinary", VIEWER, designated), "ordinary");
  assert.equal(classifyConversation(rows, "missing", VIEWER, designated), null);
});
