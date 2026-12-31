export type Workspace = {
  id: string;
  name: string;
  slug: string;
  description?: string;
  role?: string;
  joined_at?: string;
  /** Permissions granted by this user's role in this workspace. */
  permissions?: string[];
  created_by_user_id?: string;
  created_at?: string;
  /**
   * Workspace-wide "Get set up" card. Default-on server side, so it is only
   * ever false when an owner or admin turned it off.
   */
  onboarding_enabled?: boolean;
  /** Workspace default UI locale; null when the workspace has none. */
  default_locale?: string | null;
};

export type UserProfile = {
  id: string;
  user_id: string;
  display_name?: string | null;
  email?: string | null;
  avatar_url?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  bio?: string | null;
  phone_number?: string | null;
  timezone?: string | null;
  locale?: string | null;
  date_of_birth?: string | null;
  website_url?: string | null;
  location?: string | null;
  custom_data: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
} & Record<string, unknown>;

export function getProfileField(
  profile: UserProfile | null | undefined,
  key: string,
  fallback: unknown = null
): unknown {
  if (!profile) return fallback ?? null;
  if (key === "__proto__" || key === "constructor" || key === "prototype") return fallback ?? null;
  const top = (profile as Record<string, unknown>)[key];
  if (top !== undefined) return top;
  if (profile.custom_data && (profile.custom_data as Record<string, unknown>)[key] !== undefined) {
    return (profile.custom_data as Record<string, unknown>)[key];
  }
  return fallback ?? null;
}

export function formatDisplayName(firstName?: string | null, lastName?: string | null, fallback?: string | null): string {
  const fn = (firstName ?? "").trim();
  const ln = (lastName ?? "").trim();
  if (fn && ln) return `${fn} ${ln[0].toUpperCase()}.`;
  if (fn) return fn;
  if (ln) return ln;
  return (fallback ?? "").trim();
}

export function getDisplayNameFromProfile(profile?: UserProfile | null, fallback?: string | null): string {
  if (!profile) return (fallback ?? "").trim();
  return formatDisplayName(profile.first_name, profile.last_name, fallback ?? undefined);
}

export function getDisplayName(identity?: Identity | null): string {
  if (!identity) return "U";
  const fromProfile = getDisplayNameFromProfile(identity.profile, undefined);
  if (fromProfile) return fromProfile;
  // Fallback to deprecated display_name or email prefix
  if (identity.display_name) {
    // If display_name looks like "First Last", convert to "First L." for consistency
    const parts = identity.display_name.trim().split(/\s+/);
    if (parts.length >= 2) return formatDisplayName(parts[0], parts.slice(1).join(" "), identity.display_name);
    return identity.display_name;
  }
  return identity.email?.split("@")[0] ?? "U";
}

/** Display name for any row carrying a legacy display_name plus optional first/last names (members, conversation participants). */
type DisplayNameRow = { display_name: string; first_name?: string | null; last_name?: string | null };

export function getDisplayNameFromRow(row: DisplayNameRow): string {
  if (row.first_name || row.last_name) return formatDisplayName(row.first_name, row.last_name, row.display_name);
  // Fallback: convert legacy "First Last" display_name to "First L." for consistency
  if (row.display_name) {
    const parts = row.display_name.trim().split(/\s+/);
    if (parts.length >= 2) return formatDisplayName(parts[0], parts.slice(1).join(" "), row.display_name);
    return row.display_name;
  }
  return row.display_name;
}

/** One shared `${name} (${email})` label for member pickers (trigger + options). */
export function memberOptionLabel(member: DisplayNameRow & { email: string }): string {
  return `${getDisplayNameFromRow(member)} (${member.email})`;
}

export type Identity = {
  id: string;
  email: string;
  /** @deprecated — use profile.first_name/last_name via getDisplayName() */
  display_name: string;
  avatar_url?: string;
  workspaces: Workspace[];
  permissions: string[];
  /** Backend SINGLE_WORKSPACE flag: one shared workspace, no switching/deletes. */
  single_workspace?: boolean;
  /** Bootstrap superuser (SUPERADMIN_EMAIL): manages global scheduled jobs. */
  is_superuser?: boolean;
  /** True when the account has a password (own-session /me only). */
  password_set?: boolean;
  profile?: UserProfile;
};

export type AdminUser = {
  id: string;
  email: string;
  display_name: string;
  is_active: boolean;
  is_superuser: boolean;
  /** `iso_or_none` in the API, so a stored null arrives as JSON `null`. */
  created_at?: string | null;
  workspaces?: Array<{ id: string; name: string; slug: string; role: string }>;
};

export type Role = {
  id: string;
  workspace_id: string;
  name: string;
  description?: string;
  permissions: string[];
  system: boolean;
  created_at?: string;
};

/**
 * The domain `ck_workspace_members_status` in `apps/api/src/models/workspace.py`
 * enforces, so it is copied off the constraint rather than enumerated. The API
 * writes `active` and `suspended`; `invited` has no writer and survives only as
 * a pre-0017 value, and is kept so narrowing does not strip the Suspend action
 * from such a row.
 */
export type MemberStatus = "active" | "invited" | "suspended";

/**
 * What the admin users list shows for `AdminUser.is_active`; not a stored value.
 *
 * Its `"active"` collapses into `MemberStatus`'s `"active"` in
 * `StatusBadgeStatus`, so the two meanings share one badge variant. They
 * currently agree on `secondary`; a per-meaning variant needs a discriminated
 * map, not a flat `Record`.
 */
export type AdminUserStatus = "active" | "disabled";

export type Member = {
  id: string;
  email: string;
  /** @deprecated — use first_name/last_name via getDisplayNameFromRow() */
  display_name: string;
  first_name?: string | null;
  last_name?: string | null;
  avatar_url?: string;
  membership_id: string;
  role_id: string;
  role: string;
  status: MemberStatus;
  is_support_user: boolean;
  joined_at?: string;
};

export type SupportUser = {
  id: string;
  display_name: string;
  avatar_url?: string | null;
};

export type InvitationStatus =
  | "pending"
  | "declined"
  | "accepted"
  | "revoked"
  | "expired";

export type Invitation = {
  id: string;
  workspace_id: string;
  email: string;
  role_id: string;
  invited_by_user_id?: string;
  token: string;
  status: InvitationStatus;
  expires_at?: string;
  accepted_at?: string;
  created_at?: string;
  /** Present on the recipient-facing list: the workspace being joined. */
  workspace_name?: string;
  /** Present on the recipient-facing list: display name of the inviter. */
  invited_by_name?: string;
  /** Pending invitation whose expiry has already passed. */
  expired?: boolean;
};

export type NotificationChannel = "in-app" | "email" | "off";

export type NotificationPreferences = {
  channels: Record<string, NotificationChannel>;
  digest_enabled: boolean;
};

export type NotificationType = {
  key: string;
  label: string;
};

export type Notification = {
  id: string;
  workspace_id: string;
  workspace_name?: string;
  type: string;
  title: string;
  body?: string;
  payload?: Record<string, unknown>;
  acknowledged: boolean;
  acknowledged_at?: string;
  created_at?: string;
};

export type Conversation = {
  id: string;
  workspace_id: string;
  title: string | null;
  created_by_user_id: string;
  last_message_at: string | null;
  last_message_preview: string | null;
  unread_count: number;
  is_archived: boolean;
  participants: Array<{
    type: "user" | "agent";
    id: string;
    /** @deprecated — use first_name/last_name via getDisplayNameFromRow() */
    display_name: string;
    first_name?: string | null;
    last_name?: string | null;
    avatar_url?: string | null;
    email?: string | null;
  }>;
  message_count?: number;
  created_at: string;
  updated_at: string;
  /** Embedded first message when the conversation was just created */
  first_message?: Message;
};

export type Message = {
  id: string;
  conversation_id: string;
  sender_type: "user" | "agent";
  sender_id: string;
  sender_name: string;
  sender_avatar_url?: string | null;
  sender_email?: string | null;
  body: string;
  body_html?: string | null;
  created_at: string;
  updated_at?: string;
};

export type ApiKey = {
  id: string;
  workspace_id: string;
  name: string;
  /** Display prefix of the secret (e.g. `sk_live_AbCdEfGh`). */
  key_prefix: string;
  permissions: string[];
  created_by_user_id?: string;
  last_used_at?: string;
  /** Optional hard expiry; the key is rejected once this passes. */
  expires_at?: string | null;
  /** Lifetime authenticated uses; null usage_quota = unlimited. */
  usage_count?: number;
  usage_quota?: number | null;
  /** Uses in the current calendar month — the window usage_quota caps. */
  usage_window_count?: number;
  /** First instant of the current calendar month (UTC), or null before first
   *  use. It is the month boundary, so it can predate the key's own first use. */
  usage_window_start?: string | null;
  revoked_at?: string;
  created_at?: string;
};

/** POST /api-keys response — the raw `key` is only returned once. */
export type ApiKeyCreated = ApiKey & {
  key: string;
};

export type AuditLogEntry = {
  id: string;
  workspace_id: string;
  actor_user_id?: string | null;
  /** Resolved display name of the actor; absent for system entries. */
  actor_display_name?: string | null;
  resource_type: string;
  resource_id: string;
  action: string;
  details?: Record<string, unknown>;
  ip_address?: string | null;
  created_at?: string;
};

export type JobParamSpec = {
  type: "int" | "float" | "string" | "password" | "date";
  default?: unknown;
  min?: number;
  max?: number;
  max_length?: number;
  label?: string;
  help?: string;
};

export type ScheduledJob = {
  id: string;
  key: string;
  workspace_id: string | null;
  scope: "workspace" | "global";
  name: string;
  description: string;
  cron_schedule: string;
  params_schema: Record<string, JobParamSpec>;
  params: Record<string, unknown>;
  enabled: boolean;
  missed_policy: "single" | "ignore";
  timeout_seconds: number;
  next_run_at?: string | null;
  last_run_at?: string | null;
  created_at?: string;
  updated_at?: string;
};

export type JobRunStatus =
  | "pending"
  | "running"
  | "success"
  | "failed"
  | "timed_out";

export type JobRun = {
  id: string;
  definition_id: string;
  workspace_id: string | null;
  status: JobRunStatus;
  trigger: "scheduled" | "manual";
  actor_user_id?: string | null;
  scheduled_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms?: number | null;
  error?: string | null;
  params?: Record<string, unknown>;
  created_at?: string;
};

export type JobLogEntry = {
  seq: number;
  ts: string;
  level: string;
  message: string;
};

export type WebhookSubscription = {
  id: string;
  workspace_id: string;
  url: string;
  events: string[];
  active: boolean;
  created_at?: string;
  updated_at?: string;
};

export type WebhookSubscriptionCreated = WebhookSubscription & {
  secret: string;
};

export type WebhookDeliveryStatus =
  | "pending"
  | "success"
  | "failed"
  | "exhausted";

export type WorkspaceSearchResult = {
  type: "conversation" | "message" | "member" | "job" | "notification";
  id: string;
  title?: string | null;
  snippet?: string | null;
  conversation_id?: string;
};

export type WorkspaceSearchResponse = {
  query: string;
  results: WorkspaceSearchResult[];
};

export type WebhookDelivery = {
  id: string;
  subscription_id: string;
  workspace_id: string;
  event_type: string;
  subject: string;
  status: WebhookDeliveryStatus;
  attempt_count: number;
  next_retry_at?: string | null;
  response_status?: number | null;
  error?: string | null;
  event_id?: string | null;
  correlation_id?: string | null;
  created_at?: string;
};

export type OAuthIdentity = {
  id: string;
  provider: string;
  email: string | null;
  created_at: string | null;
};
