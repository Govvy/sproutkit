const IDENTITY_KEY = "tf_identity";
// Per-user selection: the last workspace each user had open is restored on
// their next login. The shared key is the pre-upgrade fallback, adopted once.
const WORKSPACE_PREFIX = "tf_workspace_id:";
const LEGACY_WORKSPACE_KEY = "tf_workspace_id";
const PENDING_INVITATION_KEY = "tf_pending_invitation";
const RETURN_TO_KEY = "tf_return_to";
const LAST_SIGNIN_METHOD_KEY = "tf_last_signin_method";
const PENDING_SIGNIN_METHOD_KEY = "tf_pending_signin_method";

export const PASSWORD_SIGNIN_METHOD = "password";

/**
 * Storage wrapper resilient to blocked/partitioned storage (e.g. sandboxed
 * iframes where `localStorage` access throws). Falls back to in-memory
 * storage so the app still renders; persistence is best-effort.
 */
function createSafeStorage() {
  const memory = new Map<string, string>();

  function getStore(): Storage | null {
    try {
      return window.localStorage;
    } catch {
      return null;
    }
  }

  return {
    get(key: string): string | null {
      const store = getStore();
      if (store) {
        try {
          return store.getItem(key);
        } catch {
          /* fall through to memory */
        }
      }
      return memory.has(key) ? (memory.get(key) as string) : null;
    },
    set(key: string, value: string): void {
      memory.set(key, value);
      const store = getStore();
      if (store) {
        try {
          store.setItem(key, value);
        } catch {
          /* memory copy already written */
        }
      }
    },
    remove(key: string): void {
      memory.delete(key);
      const store = getStore();
      if (store) {
        try {
          store.removeItem(key);
        } catch {
          /* ignore */
        }
      }
    },
  };
}

const storage = createSafeStorage();

type TokensListener = () => void;
const tokensListeners = new Set<TokensListener>();

// A throwing listener would skip every later listener and propagate out of
// setTokens, breaking the sign-in path that triggered it. So the error is
// swallowed, but never silently: dev logs the subscriber and its error
// (process.env.NODE_ENV is inlined by Vite, so this drops out of a build).
function notifyTokensChanged(): void {
  tokensListeners.forEach((listener) => {
    try {
      listener();
    } catch (e) {
      if (process.env.NODE_ENV !== "production") {
        console.error("[tokenStore] listener threw", listener, e);
      }
    }
  });
}

// Access token lives in module memory only: the refresh token is an HttpOnly
// cookie (JS can never read it) and nothing persistent may hold either token.
let accessToken: string | null = null;

export const tokenStore = {
  getAccess: () => accessToken,
  setTokens: (access: string) => {
    accessToken = access;
    notifyTokensChanged();
  },
  clear: () => {
    accessToken = null;
    storage.remove(IDENTITY_KEY);
    // Only the legacy shared workspace key is safe to drop blindly: the
    // per-user entry belongs to whoever logs in next and is restored then.
    storage.remove(WORKSPACE_PREFIX + "legacy");
    storage.remove(LEGACY_WORKSPACE_KEY);
    storage.remove(PENDING_INVITATION_KEY);
    // The session is over without an intentional redirect, so a destination
    // recorded by the guard belongs to whoever signs in next, not to them.
    storage.remove(RETURN_TO_KEY);
    notifyTokensChanged();
  },
  /** Logout variant: also drops the signing-out user's workspace selection. */
  clearForUser: (userId?: string | null) => {
    accessToken = null;
    storage.remove(IDENTITY_KEY);
    storage.remove(PENDING_INVITATION_KEY);
    // An explicit logout returns nowhere, so a destination recorded by an
    // earlier guard redirect must not survive into the next sign-in.
    storage.remove(RETURN_TO_KEY);
    workspaceStore.clear(userId);
    notifyTokensChanged();
  },
  /**
   * Subscribe to token changes (login, refresh, logout). Returns an
   * unsubscribe function. Used by the realtime socket to reconnect with a
   * fresh token instead of retrying with a stale one.
   */
  onTokensChanged: (listener: TokensListener) => {
    tokensListeners.add(listener);
    return () => tokensListeners.delete(listener);
  },
};

export const identityStore = {
  get: () => {
    const raw = storage.get(IDENTITY_KEY);
    return raw ? JSON.parse(raw) : null;
  },
  set: (identity: unknown) => storage.set(IDENTITY_KEY, JSON.stringify(identity)),
  clear: () => storage.remove(IDENTITY_KEY),
};

/**
 * The single source of truth for the active workspace id.
 *
 * `stored` persists the selection per user. `active` mirrors it in memory
 * so the header, the context, and permission checks resolve identically
 * without re-deriving from different stores at different times.
 */
let active: string | null = null;

export function getActiveWorkspaceId(): string | null {
  return active;
}

export function setActiveWorkspaceId(id: string | null): void {
  active = id;
}

export const workspaceStore = {
  get: (userId?: string | null) => {
    if (userId) {
      const own = storage.get(WORKSPACE_PREFIX + userId);
      if (own) return own;
    }
    const legacy =
      storage.get(WORKSPACE_PREFIX + "legacy") ?? storage.get(LEGACY_WORKSPACE_KEY);
    if (legacy && userId) {
      // Adopt the pre-upgrade selection for this user, then drop the
      // shared key so it can never leak across users.
      storage.set(WORKSPACE_PREFIX + userId, legacy);
      storage.remove(LEGACY_WORKSPACE_KEY);
    }
    return legacy;
  },
  set: (id: string, userId?: string | null) =>
    storage.set(WORKSPACE_PREFIX + (userId ?? "legacy"), id),
  clear: (userId?: string | null) => {
    if (userId) storage.remove(WORKSPACE_PREFIX + userId);
    storage.remove(WORKSPACE_PREFIX + "legacy");
    storage.remove(LEGACY_WORKSPACE_KEY);
  },
};

/**
 * Reset the outgoing session's selection state before new tokens land.
 * Called by `postCredentials()` on the sign-in paths it wraps (login,
 * register, 2FA) and directly by the OAuth code exchange before its POST:
 * the in-memory active id is read synchronously by the
 * header and the dataProvider, so a stale one would scope the incoming user's
 * first requests to the previous workspace.
 * Per-user entries stay — the incoming user gets their own selection back.
 */
export function resetSessionState(): void {
  workspaceStore.clear();
  setActiveWorkspaceId(null);
  identityStore.clear();
}

const ONBOARDING_PREFIX = "tf_onboarding_dismissed:";

const onboardingKey = (workspaceId: string, userId?: string | null) =>
  ONBOARDING_PREFIX + (userId ?? "legacy") + ":" + workspaceId;

export const onboardingStore = {
  isDismissed: (workspaceId: string, userId?: string | null) =>
    storage.get(onboardingKey(workspaceId, userId)) === "1",
  dismiss: (workspaceId: string, userId?: string | null) =>
    storage.set(onboardingKey(workspaceId, userId), "1"),
  /** Undo this user's own dismissal, bringing the card back. */
  clear: (workspaceId: string, userId?: string | null) =>
    storage.remove(onboardingKey(workspaceId, userId)),
};

/**
 * Invitation token from an emailed link, kept across the sign in / register
 * round trip so the auth provider can return the user to the accept page.
 */
export const pendingInvitationStore = {
  get: () => storage.get(PENDING_INVITATION_KEY),
  set: (token: string) => storage.set(PENDING_INVITATION_KEY, token),
  clear: () => storage.remove(PENDING_INVITATION_KEY),
};

/**
 * Where the auth guard denied a signed-out visitor, kept across the sign-in
 * round trip. Storage rather than router state because the SSO hop leaves the
 * page and comes back on a fresh URL.
 */
export const returnToStore = {
  set: (path: string) => storage.set(RETURN_TO_KEY, path),
  /** Read once and clear: the destination is spent the moment it is used. */
  take: () => {
    const path = storage.get(RETURN_TO_KEY);
    storage.remove(RETURN_TO_KEY);
    return path;
  },
  clear: () => storage.remove(RETURN_TO_KEY),
};

/**
 * Last completed sign-in method, badged on the login page. UI preference
 * only: never a session marker, so token clears and session resets leave
 * both keys alone. The pending value records the latest attempt (provider
 * click or password submit, overwriting any previous pending) because the
 * OAuth callback carries no provider id; only a successful completion
 * promotes it to the completed value. A failed or cancelled attempt leaves
 * the completed value unchanged and may leave a pending value behind, which
 * renders nothing and is overwritten or spent by the next attempt.
 */
export const lastSigninStore = {
  get: () => storage.get(LAST_SIGNIN_METHOD_KEY),
  /** Record a completed method (password success) and spend any pending. */
  set: (method: string) => {
    storage.set(LAST_SIGNIN_METHOD_KEY, method);
    storage.remove(PENDING_SIGNIN_METHOD_KEY);
  },
  clear: () => storage.remove(LAST_SIGNIN_METHOD_KEY),
  setPending: (method: string) => storage.set(PENDING_SIGNIN_METHOD_KEY, method),
  getPending: () => storage.get(PENDING_SIGNIN_METHOD_KEY),
  clearPending: () => storage.remove(PENDING_SIGNIN_METHOD_KEY),
  /** Promote the pending method to completed; null (last unchanged) if none. */
  promotePending: (): string | null => {
    const pending = storage.get(PENDING_SIGNIN_METHOD_KEY);
    if (!pending) return null;
    storage.set(LAST_SIGNIN_METHOD_KEY, pending);
    storage.remove(PENDING_SIGNIN_METHOD_KEY);
    return pending;
  },
  /** 2FA completion: a parked provider pending wins, otherwise password. */
  completePendingOrPassword: (): string => {
    const promoted = lastSigninStore.promotePending();
    if (promoted) return promoted;
    lastSigninStore.set(PASSWORD_SIGNIN_METHOD);
    return PASSWORD_SIGNIN_METHOD;
  },
  /**
   * The method to badge against the current `/auth/config`, or null. A
   * stored value that no longer resolves (unlisted provider, password while
   * disabled, garbage) is removed so it cannot badge a later visit. When the
   * config failed to load (`configLoaded: false`) nothing resolves and the
   * stored value is retained: a transient failure is not an empty config.
   */
  resolveBadge: (available: {
    passwordEnabled: boolean;
    providerIds: readonly string[];
    configLoaded?: boolean;
  }): string | null => {
    if (available.configLoaded === false) return null;
    const method = storage.get(LAST_SIGNIN_METHOD_KEY);
    if (!method) return null;
    const valid =
      method === PASSWORD_SIGNIN_METHOD
        ? available.passwordEnabled
        : available.providerIds.includes(method);
    if (!valid) {
      storage.remove(LAST_SIGNIN_METHOD_KEY);
      return null;
    }
    return method;
  },
};
