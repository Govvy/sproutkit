import type { Page } from "playwright/test";
import type { Identity } from "../src/types";

export const IDENTITY: Identity = {
  id: "user-1",
  email: "e2e@example.com",
  display_name: "E2E User",
  profile: {
    id: "profile-1",
    user_id: "user-1",
    first_name: "E2E",
    last_name: "User",
    custom_data: {},
  },
  is_superuser: true,
  password_set: true,
  permissions: ["*"],
  workspaces: [{ id: "ws-1", name: "Acme Corp", slug: "acme-corp", role: "owner" }],
  single_workspace: true,
};

export const ACCESS_TOKEN = [
  btoa(JSON.stringify({ alg: "HS256", typ: "JWT" })),
  btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600, sub: "user-1" })),
  "sig",
].join(".");

/**
 * Fulfill every backend call so the app runs with no API process. The session
 * endpoints decide auth; the list endpoints answer the requested `_start`/`_end`
 * window of the fixture with `x-total-count` set to the fixture's length, like
 * the backend's capped pages; `/auth/config` must report registration_enabled,
 * or RegisterPage bounces to /login.
 *
 * The returned `signIn()` flips the mocked session mid-test; specs with a
 * custom credential route (e.g. a 2FA verify override) call it inside that
 * route handler, on success only. Plain password sign-in needs no flip:
 * `mockApi` establishes the session on `POST /auth/login`, like the real
 * cookie. Specs that do not need it ignore the return value.
 */
export async function mockApi(
  page: Page,
  {
    signedIn,
    identity = IDENTITY,
    lists = {},
    revokeOn = [],
  }: {
    signedIn: boolean;
    identity?: Identity;
    /**
     * Rows for a `/api/v1/<resource>` list call, answered as the requested
     * `_start`/`_end` window with `x-total-count` set to the fixture's length;
     * every other list answers `[]` with `x-total-count: 0`. Values are only
     * `JSON.stringify`-ed, so any JSON value works. A prototype-named key is
     * seedable only through `Object.defineProperty` — a literal `__proto__:`
     * key sets the object's prototype, not a key.
     */
    lists?: Record<string, unknown>;
    /** Path suffixes answered 401 `{detail: "session revoked"}` once, then normal — mid-session sign-out. */
    revokeOn?: string[];
  },
) {
  const session = { signedIn };
  const revocations = new Set<string>();
  await page.route("**/api/v1/**", async (route) => {
    const reply = (status: number, body: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith("/auth/refresh")) {
      if (!session.signedIn) return reply(401, { detail: "No refresh token" });
      return reply(200, { access_token: ACCESS_TOKEN, token_type: "bearer" });
    }
    if (pathname.endsWith("/auth/me")) {
      if (!session.signedIn) return reply(401, { detail: "Not authenticated" });
      return reply(200, identity);
    }
    if (pathname.endsWith("/auth/oauth/token")) {
      // The exchange is what establishes the session, so the /auth/me the
      // callback page sends next is already authenticated.
      session.signedIn = true;
      return reply(200, { access_token: ACCESS_TOKEN, token_type: "bearer" });
    }
    if (pathname.endsWith("/auth/login")) {
      // Pinned to mockApi's generic handler only (PC2-03): the password POST
      // establishes the session, so a boot re-check on /login before the
      // form is submitted cannot restore it. mockApiTwoFactor's challenge
      // route for this path must not set the session.
      session.signedIn = true;
      return reply(200, { access_token: ACCESS_TOKEN, token_type: "bearer" });
    }
    if (pathname.endsWith("/auth/config")) {
      return reply(200, {
        registration_enabled: true,
        password_enabled: true,
        oauth_enabled: false,
        providers: [],
      });
    }
    if (pathname.endsWith("/auth/logout")) {
      // The revocation ends the cookie session too: a later boot refresh
      // must be rejected, exactly like the real backend.
      session.signedIn = false;
      return route.fulfill({ status: 204, body: "" });
    }
    if (revokeOn.some((suffix) => pathname.endsWith(suffix))) {
      // One-shot: the replay after sign-in must get a 200 or the destination
      // page itself bounces straight back to /login.
      if (!revocations.has(pathname)) {
        // A revoked session is dead server-side too: flip the mock so the
        // /login boot after the bounce does not silently restore the session.
        session.signedIn = false;
        revocations.add(pathname);
        return reply(401, { detail: "session revoked" });
      }
    }
    const resource = pathname.slice("/api/v1/".length);
    // simple-rest pages every list with `_start`/`_end`; honor the window so a
    // seed longer than one page reproduces the backend's capped pages, and
    // report the fixture length as the total. A `0` total falls back to
    // `data.length` in simple-rest, exactly like a missing header did.
    const replyList = (body: unknown) => {
      const total = Array.isArray(body) ? body.length : 0;
      let data = body;
      if (Array.isArray(body)) {
        const params = new URL(route.request().url()).searchParams;
        const startParam = params.get("_start");
        const endParam = params.get("_end");
        // `Number(null)` is 0, so a missing param must stay missing — otherwise
        // an unpaged fetch would slice to an empty page.
        const start = startParam === null ? NaN : Number(startParam);
        const end = endParam === null ? NaN : Number(endParam);
        if (Number.isInteger(start) && Number.isInteger(end) && start >= 0 && end >= start)
          data = body.slice(start, end);
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        headers: { "x-total-count": String(total) },
        body: JSON.stringify(data),
      });
    };
    // Own-property only: `in` walks Object.prototype, so `toString` would serve
    // `JSON.stringify` of an inherited function, which is undefined. `Object.hasOwn`
    // needs lib ES2022; tsconfig pins ES2020.
    if (Object.prototype.hasOwnProperty.call(lists, resource)) return replyList(lists[resource]);
    return replyList([]);
  });
  return { signIn: () => void (session.signedIn = true) };
}

/**
 * Same session mocks with the two 2FA endpoints added: password sign-in is
 * answered with a `2fa_required` challenge and `/auth/2fa/login` accepts any
 * code and establishes the session. Separate from `mockApi` because its route
 * for `/auth/login` would turn the plain sign-in helper into a challenge loop.
 */
export async function mockApiTwoFactor(
  page: Page,
  { signedIn, revokeOn = [] }: { signedIn: boolean; revokeOn?: string[] },
) {
  const session = { signedIn };
  const revocations = new Set<string>();
  await page.route("**/api/v1/**", async (route) => {
    const reply = (status: number, body: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith("/auth/refresh")) {
      if (!session.signedIn) return reply(401, { detail: "No refresh token" });
      return reply(200, { access_token: ACCESS_TOKEN, token_type: "bearer" });
    }
    if (pathname.endsWith("/auth/me")) {
      if (!session.signedIn) return reply(401, { detail: "Not authenticated" });
      return reply(200, IDENTITY);
    }
    if (pathname.endsWith("/auth/config")) {
      return reply(200, {
        registration_enabled: true,
        password_enabled: true,
        oauth_enabled: false,
        providers: [],
      });
    }
    if (pathname.endsWith("/auth/logout")) {
      session.signedIn = false;
      return route.fulfill({ status: 204, body: "" });
    }
    if (revokeOn.some((suffix) => pathname.endsWith(suffix)) && !revocations.has(pathname)) {
      session.signedIn = false;
      revocations.add(pathname);
      return reply(401, { detail: "session revoked" });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: { "x-total-count": "0" },
      body: "[]",
    });
  });
  // Password sign-in challenges 2FA; the verify call establishes the session.
  await page.route("**/api/v1/auth/login", async (route) =>
    route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({
        detail: { code: "2fa_required", challenge_token: "e2e-challenge" },
      }),
    }),
  );
  await page.route("**/api/v1/auth/2fa/login", async (route) => {
    session.signedIn = true;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ access_token: ACCESS_TOKEN, token_type: "bearer" }),
    });
  });
  return { signIn: () => void (session.signedIn = true) };
}
