import { strict as assert } from "node:assert";
import { test } from "node:test";

import {
  getActiveWorkspaceId,
  identityStore,
  lastSigninStore,
  onboardingStore,
  resetSessionState,
  returnToStore,
  setActiveWorkspaceId,
  tokenStore,
  workspaceStore,
} from "./storage.ts";

/** Run `body` against a localStorage of its own, handing it the backing map. */
function withLocalStorage(body: (backing: Map<string, string>) => void) {
  const backing = new Map<string, string>();
  const fake = {
    getItem: (k: string) => (backing.has(k) ? (backing.get(k) as string) : null),
    setItem: (k: string, v: string) => {
      backing.set(k, v);
    },
    removeItem: (k: string) => {
      backing.delete(k);
    },
  };
  const real = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "window", {
    value: { localStorage: fake },
    configurable: true,
  });
  try {
    body(backing);
  } finally {
    if (real) Object.defineProperty(globalThis, "window", real);
    else delete (globalThis as Record<string, unknown>)["window"];
  }
}

// The in-memory fallback outlives a test, so each onboarding test clears what it set.
function clearOnboarding() {
  for (const workspaceId of ["w1", "w2"])
    for (const userId of ["u1", "u2", null]) onboardingStore.clear(workspaceId, userId);
}

test("clear() undoes only the caller's own dismissal for that workspace", (t) => {
  t.after(clearOnboarding);
  onboardingStore.dismiss("w1", "u1");
  onboardingStore.dismiss("w2", "u1");
  onboardingStore.dismiss("w1", "u2");
  assert.equal(onboardingStore.isDismissed("w1", "u1"), true);
  assert.equal(onboardingStore.isDismissed("w2", "u1"), true);
  assert.equal(onboardingStore.isDismissed("w1", "u2"), true);

  onboardingStore.clear("w1", "u1");
  assert.equal(onboardingStore.isDismissed("w1", "u1"), false);
  assert.equal(onboardingStore.isDismissed("w2", "u1"), true);
  assert.equal(onboardingStore.isDismissed("w1", "u2"), true);
});

test("a dismissal without a user id is stored under one legacy key", (t) => {
  t.after(clearOnboarding);
  withLocalStorage((backing) => {
    onboardingStore.dismiss("w1");
    assert.deepEqual([...backing], [["tf_onboarding_dismissed:legacy:w1", "1"]]);
    assert.equal(onboardingStore.isDismissed("w1", null), true);
    assert.equal(onboardingStore.isDismissed("w1", "u1"), false);

    onboardingStore.clear("w1", null);
    assert.equal(onboardingStore.isDismissed("w1"), false);
  });
});

// Covers what the helper does, not that each sign-in path calls it.
test("resetSessionState() clears the active workspace and identity, and keeps per-user entries", () => {
  setActiveWorkspaceId("w1");
  workspaceStore.set("w1");
  workspaceStore.set("w2", "u2");
  identityStore.set({ id: "u1" });

  resetSessionState();

  assert.equal(getActiveWorkspaceId(), null);
  assert.equal(workspaceStore.get(), null);
  assert.equal(identityStore.get(), null);
  // The incoming user's own selection survives — seedWorkspace reads it back.
  assert.equal(workspaceStore.get("u2"), "w2");
});

test("resetSessionState() removes the identity key instead of storing \"null\"", () => {
  withLocalStorage((backing) => {
    identityStore.set({ id: "u1" });
    assert.equal(backing.get("tf_identity"), JSON.stringify({ id: "u1" }));

    resetSessionState();

    assert.equal(backing.has("tf_identity"), false, "key must be removed, not \"null\"");
    assert.equal(identityStore.get(), null);
  });
});

test("tokenStore.clear() drops the guard-recorded sign-in destination", () => {
  returnToStore.set("/api-keys?page=2");

  tokenStore.clear();

  assert.equal(returnToStore.take(), null);
});

test("tokenStore.clear() drops the destination after a token is also set", () => {
  tokenStore.setTokens("t");
  returnToStore.set("/api-keys?page=2");

  tokenStore.clear();

  assert.equal(returnToStore.take(), null);
});

test("returnToStore.take() returns the stored path and clears it", () => {
  returnToStore.set("/api-keys?page=2");

  assert.equal(returnToStore.take(), "/api-keys?page=2");
  assert.equal(returnToStore.take(), null);
});

test("returnToStore.take() is null when nothing was stored", () => {
  returnToStore.take();

  assert.equal(returnToStore.take(), null);
});

test("a throwing token listener is traced and cannot break the others", () => {
  const boom = new Error("socket failed");
  const throwing = () => {
    throw boom;
  };
  const logged: unknown[][] = [];
  const realError = console.error;
  console.error = (...args: unknown[]) => {
    logged.push(args);
  };
  const notified: string[] = [];
  const offThrowing = tokenStore.onTokensChanged(throwing);
  const offNext = tokenStore.onTokensChanged(() => notified.push("next"));

  try {
    tokenStore.setTokens("token");
  } finally {
    offThrowing();
    offNext();
    console.error = realError;
  }

  assert.deepEqual(notified, ["next"], "later listeners still run");
  assert.equal(logged.length, 1, "the swallowed error leaves a trace");
  assert.match(String(logged[0][0]), /tokenStore/);
  assert.equal(logged[0][1], throwing, "the subscriber is logged");
  assert.equal(logged[0][2], boom, "the error is logged");
});

const bothProviders = { passwordEnabled: true, providerIds: ["google", "github"] };

function clearLastSignin() {
  lastSigninStore.clear();
  lastSigninStore.clearPending();
}

test("lastSigninStore.set()/get()/clear() round-trips the completed method", () => {
  clearLastSignin();
  assert.equal(lastSigninStore.get(), null);

  lastSigninStore.set("google");
  assert.equal(lastSigninStore.get(), "google");

  lastSigninStore.clear();
  assert.equal(lastSigninStore.get(), null);
  assert.equal(lastSigninStore.resolveBadge(bothProviders), null);
});

test("a pending provider is retained but never renders as the badge (AC-6)", () => {
  clearLastSignin();
  lastSigninStore.setPending("google");

  // Pending alone badges nothing and does not touch the completed value.
  assert.equal(lastSigninStore.get(), null);
  assert.equal(lastSigninStore.resolveBadge(bothProviders), null);
  assert.equal(lastSigninStore.getPending(), "google");
});

test("promotePending() promotes and spends the pending value, or leaves last alone (AC-1/AC-6)", () => {
  clearLastSignin();
  lastSigninStore.set("password");
  // No pending (e.g. a failed exchange): last is unchanged.
  assert.equal(lastSigninStore.promotePending(), null);
  assert.equal(lastSigninStore.get(), "password");

  lastSigninStore.setPending("google");
  assert.equal(lastSigninStore.promotePending(), "google");
  assert.equal(lastSigninStore.get(), "google");
  assert.equal(lastSigninStore.getPending(), null);
});

test("completePendingOrPassword() badges the parked provider, else password (AC-2/AC-7)", () => {
  clearLastSignin();
  // Provider-originated 2FA: the pending provider wins.
  lastSigninStore.setPending("github");
  assert.equal(lastSigninStore.completePendingOrPassword(), "github");
  assert.equal(lastSigninStore.get(), "github");
  assert.equal(lastSigninStore.getPending(), null);

  clearLastSignin();
  // Password-originated 2FA: no provider pending, so password wins.
  assert.equal(lastSigninStore.completePendingOrPassword(), "password");
  assert.equal(lastSigninStore.get(), "password");
});

test("set() completes a method and drops a stale pending provider (AC-6)", () => {
  clearLastSignin();
  // Cancelled provider attempt, then a password sign-in completes.
  lastSigninStore.setPending("google");
  lastSigninStore.set("password");

  assert.equal(lastSigninStore.get(), "password");
  assert.equal(lastSigninStore.getPending(), null);
});

test("resolveBadge() keeps a valid method and clears a stale provider (AC-1/AC-4)", () => {
  clearLastSignin();
  lastSigninStore.set("google");
  assert.equal(lastSigninStore.resolveBadge(bothProviders), "google");
  assert.equal(lastSigninStore.get(), "google");

  assert.equal(lastSigninStore.resolveBadge({ passwordEnabled: true, providerIds: ["github"] }), null);
  assert.equal(lastSigninStore.get(), null, "stale provider key is removed");
});

test("resolveBadge() clears password when password is disabled, and garbage values (AC-4)", () => {
  clearLastSignin();
  lastSigninStore.set("password");
  assert.equal(lastSigninStore.resolveBadge({ passwordEnabled: true, providerIds: [] }), "password");
  assert.equal(lastSigninStore.resolveBadge({ passwordEnabled: false, providerIds: ["google"] }), null);
  assert.equal(lastSigninStore.get(), null);

  lastSigninStore.set("not-a-method");
  assert.equal(lastSigninStore.resolveBadge(bothProviders), null);
  assert.equal(lastSigninStore.get(), null, "unknown stored value is removed");
});

test("resolveBadge() on a config-load failure badges nothing and retains the key (#2029 R1)", () => {
  clearLastSignin();
  lastSigninStore.set("google");
  // Transient /auth/config failure: loaded=false must not be read as a
  // legitimately empty config, so the still-valid key survives.
  assert.equal(
    lastSigninStore.resolveBadge({ passwordEnabled: false, providerIds: [], configLoaded: false }),
    null,
  );
  assert.equal(lastSigninStore.get(), "google", "stored method is retained on load failure");
  // A later successful load resolves the retained key normally.
  assert.equal(lastSigninStore.resolveBadge(bothProviders), "google");
});

test("logout/session resets do not clear the last-used method (AC-8)", () => {
  clearLastSignin();
  lastSigninStore.set("google");

  tokenStore.clear();
  assert.equal(lastSigninStore.get(), "google");
  resetSessionState();
  assert.equal(lastSigninStore.get(), "google");
  tokenStore.clearForUser("u1");
  assert.equal(lastSigninStore.get(), "google");
});
