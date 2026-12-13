import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULT_APP_NAME, refreshLockName, resolveAppName } from "./appName.ts";

test("resolveAppName falls back for undefined, empty and blank values", () => {
  for (const v of [undefined, "", "   "]) assert.equal(resolveAppName(v), DEFAULT_APP_NAME);
  assert.equal(resolveAppName("Acme"), "Acme");
});

test("refreshLockName is lowercase and never starts with a dash", () => {
  assert.equal(refreshLockName("Acme"), "acme:auth-refresh");
  assert.equal(refreshLockName(undefined), "sproutkit:auth-refresh");
  assert.equal(refreshLockName(""), "sproutkit:auth-refresh");
  assert.equal(refreshLockName("--Acme"), "acme:auth-refresh");
  assert.equal(refreshLockName("---"), "sproutkit:auth-refresh");
});
