export type ConversationParticipantLike = {
  id: string;
  type?: string | null;
};

export type ConversationLike = {
  id: string;
  participants?: ReadonlyArray<ConversationParticipantLike> | null;
};

export function isSupportConversation(
  participants: ReadonlyArray<ConversationParticipantLike> | null | undefined,
  viewerId: string | null | undefined,
  designatedIds: ReadonlySet<string>,
): boolean {
  if (!viewerId || !participants || participants.length !== 2) return false;
  const others = participants.filter((p) => p.id !== viewerId);
  if (others.length !== 1) return false;
  if (!participants.some((p) => p.id === viewerId)) return false;
  const other = others[0];
  return other.type === "user" && designatedIds.has(other.id);
}

export function partitionConversations<T extends ConversationLike>(
  conversations: ReadonlyArray<T>,
  viewerId: string | null | undefined,
  designatedIds: ReadonlySet<string>,
): { support: T[]; ordinary: T[] } {
  const support: T[] = [];
  const ordinary: T[] = [];
  for (const conversation of conversations) {
    if (isSupportConversation(conversation.participants, viewerId, designatedIds)) {
      support.push(conversation);
    } else {
      ordinary.push(conversation);
    }
  }
  return { support, ordinary };
}

export function classifyConversation<T extends ConversationLike>(
  conversations: ReadonlyArray<T>,
  conversationId: string,
  viewerId: string | null | undefined,
  designatedIds: ReadonlySet<string>,
): "support" | "ordinary" | null {
  const found = conversations.find((c) => c.id === conversationId);
  if (!found) return null;
  return isSupportConversation(found.participants, viewerId, designatedIds) ? "support" : "ordinary";
}

export type ConversationSliceLike = {
  id: string;
  last_message_at?: string | null;
};

/**
 * Mirror a patched conversation (unread cleared, new preview/timestamp from
 * a live message) into every accumulated page slice that holds it, keeping
 * the slice in most-recent-activity order (same sort as the cache patch in
 * liveCache). Rows on slices other than the active page keep the stale
 * snapshot otherwise (R1). Returns the same reference when nothing matches.
 */
export function patchConversationInSlices<T extends ConversationSliceLike>(
  slices: Record<number, T[]>,
  updated: T,
): Record<number, T[]> {
  let changed = false;
  const next: Record<number, T[]> = {};
  for (const [page, rows] of Object.entries(slices)) {
    if (!rows.some((row) => row.id === updated.id)) {
      next[Number(page)] = rows;
      continue;
    }
    if (rows.find((row) => row.id === updated.id) === updated) {
      next[Number(page)] = rows;
      continue;
    }
    changed = true;
    next[Number(page)] = rows
      .map((row) => (row.id === updated.id ? updated : row))
      .sort((a, b) => (b.last_message_at ?? "").localeCompare(a.last_message_at ?? ""));
  }
  return changed ? next : slices;
}

export function shouldFetchNextPage({
  sectionMatches,
  fetchedCount,
  total,
  target = 20,
  namedPending = false,
  namedFound = false,
}: {
  sectionMatches: number;
  fetchedCount: number;
  total: number;
  target?: number;
  namedPending?: boolean;
  namedFound?: boolean;
}): boolean {
  if (namedPending && !namedFound) return fetchedCount < total;
  if (sectionMatches >= target) return false;
  return fetchedCount < total;
}
