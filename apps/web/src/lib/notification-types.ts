import type { NotificationType } from "../types";

/** Web-side titles/descriptions for the types known today. The API label wins
 * when the type is listed; these stay the fallback title (e.g. when the types
 * fetch fails) and the only source of descriptions. */
export const NOTIFICATION_TYPE_META: Record<string, { title: string; description: string }> = {
  workspace_invitation: {
    title: "Workspace invitations",
    description: "When someone invites you to join a workspace.",
  },
  member_joined: {
    title: "New members",
    description: "When someone joins one of your workspaces.",
  },
  member_role_changed: {
    title: "Role changes",
    description: "When your role or another member's role changes.",
  },
  member_removed: {
    title: "Removed members",
    description: "When a member is removed from one of your workspaces.",
  },
};

/** Fallback for types the frontend doesn't know yet: "some_new_type" → "Some new type". */
export function humanizeType(type: string): string {
  const s = type.replace(/[_-]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export type VisibleNotificationType = {
  key: string;
  label: string;
  description?: string;
};

/**
 * Ordered, deduped type list for the preferences UI: API types first (in API
 * order), then `extraTypes`, then keys already present in saved channels.
 * `apiTypes` null/undefined means the types fetch failed or has not landed,
 * so only extra/saved types render. `conversation_message` never renders.
 */
export function mergeVisibleNotificationTypes(
  apiTypes: NotificationType[] | null | undefined,
  extraTypes: string[],
  savedChannelKeys: string[],
): VisibleNotificationType[] {
  const apiLabels = new Map<string, string>();
  for (const entry of apiTypes ?? []) {
    if (entry?.key && !apiLabels.has(entry.key)) apiLabels.set(entry.key, entry.label);
  }
  const visible = new Map<string, VisibleNotificationType>();
  const add = (key: string) => {
    if (!key || key === "conversation_message" || visible.has(key)) return;
    const meta = NOTIFICATION_TYPE_META[key];
    visible.set(key, {
      key,
      label: apiLabels.get(key) || meta?.title || humanizeType(key),
      ...(meta?.description ? { description: meta.description } : {}),
    });
  };
  for (const entry of apiTypes ?? []) add(entry?.key);
  for (const key of extraTypes) add(key);
  for (const key of savedChannelKeys) add(key);
  return [...visible.values()];
}
