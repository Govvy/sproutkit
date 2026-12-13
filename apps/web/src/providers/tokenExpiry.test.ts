import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { isAccessTokenExpired } from "./tokenExpiry.ts";

const tokenWithExp = (exp: number) =>
  [
    btoa(JSON.stringify({ alg: "HS256", typ: "JWT" })),
    btoa(JSON.stringify({ exp, sub: "user-1" })),
    "sig",
  ].join(".");

test("a token with no token is not expired", () => {
  assert.equal(isAccessTokenExpired(null), false);
});

test("a future-exp token (beyond the skew buffer) is sent as-is", () => {
  const exp = Math.floor(Date.now() / 1000) + 3600;
  assert.equal(isAccessTokenExpired(tokenWithExp(exp)), false);
});

test("a past-exp token is expired and refreshed before use", () => {
  const exp = Math.floor(Date.now() / 1000) - 3600;
  assert.equal(isAccessTokenExpired(tokenWithExp(exp)), true);
});

test("an unparseable token is sent and the server decides", () => {
  assert.equal(isAccessTokenExpired("not-a-jwt"), false);
  assert.equal(isAccessTokenExpired("a.!!!.c"), false);
});

test("a token without a numeric exp is not treated as expired", () => {
  const noExp = [
    btoa(JSON.stringify({ alg: "HS256" })),
    btoa(JSON.stringify({ sub: "user-1" })),
    "sig",
  ].join(".");
  assert.equal(isAccessTokenExpired(noExp), false);
});

// `node --test` cannot load dataProvider.ts / authProvider.ts (runtime
// imports of axios / simple-rest plus `import.meta.env`), so the wiring is
// pinned by scanning the sources — same precedent as sorters.test.ts.
const readSibling = (name: string) =>
  readFileSync(join(dirname(fileURLToPath(import.meta.url)), name), "utf8");

test("dataProvider refreshes before send on an expired token, via the extracted expiry check", () => {
  const src = readSibling("dataProvider.ts");
  assert.match(src, /import \{ isAccessTokenExpired \} from "\.\/tokenExpiry"/);
  assert.match(src, /if \(isAccessTokenExpired\(access\)\) \{\s*if \(await tryRefresh\(\)\)/);
});

test("ensureSession always refreshes: no marker gate remains in the session layer", () => {
  const dataProvider = readSibling("dataProvider.ts");
  assert.match(dataProvider, /export async function ensureSession\(\): Promise<boolean> \{\s*return tryRefresh\(\);/);
  assert.doesNotMatch(dataProvider, /sessionHint|tf_has_session/);
  assert.doesNotMatch(readSibling("../utils/storage.ts"), /sessionHint|tf_has_session/);
});

test("logout awaits the revocation and fails without clearing local state", () => {
  const src = readSibling("authProvider.ts");
  const logout = src.slice(src.indexOf("logout: async () => {"), src.indexOf("check: async () => {"));
  assert.match(logout, /await post\("\/auth\/logout", \{\}\)/);
  assert.match(logout, /return \{ success: false, error: error as Error \}/);
  // The failure return precedes any local-state clearing.
  assert.ok(logout.indexOf("success: false") < logout.indexOf("clearForUser"));
});
